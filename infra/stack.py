from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_cloudfront as cf, aws_cloudfront_origins as origins
from aws_cdk import aws_cloudwatch as cw, aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_dynamodb as ddb, aws_ec2 as ec2, aws_ecr_assets as assets
from aws_cdk import aws_ecs as ecs, aws_ecs_patterns as patterns, aws_lambda as _lambda
from aws_cdk import aws_lambda_event_sources as sources, aws_rds as rds, aws_s3 as s3
from aws_cdk import aws_s3_notifications as s3n, aws_secretsmanager as sm
from aws_cdk import aws_sns as sns, aws_sns_subscriptions as subs, aws_sqs as sqs
from constructs import Construct


class CloudVaultStack(Stack):
    def __init__(self, scope: Construct, id: str, **kwargs):
        super().__init__(scope, id, **kwargs)

        vpc = ec2.Vpc(self, "Vpc", max_azs=2, nat_gateways=1)

        bucket = s3.Bucket(
            self, "Files",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )
        table = ddb.Table(
            self, "Results",
            partition_key=ddb.Attribute(name="file_id", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )
        dlq = sqs.Queue(self, "DeadLetters", retention_period=Duration.days(14))
        queue = sqs.Queue(
            self, "Uploads",
            visibility_timeout=Duration.seconds(180),
            dead_letter_queue=sqs.DeadLetterQueue(max_receive_count=3, queue=dlq),
        )
        bucket.add_event_notification(
            s3.EventType.OBJECT_CREATED, s3n.SqsDestination(queue))

        topic = sns.Topic(self, "Notifications")
        email = self.node.try_get_context("email")
        if email:
            topic.add_subscription(subs.EmailSubscription(email))

        worker = _lambda.Function(
            self, "Processor",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="processor.handler",
            code=_lambda.Code.from_asset("lambdas"),
            timeout=Duration.seconds(30),
            environment={"TABLE_NAME": table.table_name, "TOPIC_ARN": topic.topic_arn},
        )
        worker.add_event_source(sources.SqsEventSource(
            queue, batch_size=10, report_batch_item_failures=True))
        table.grant_write_data(worker)
        topic.grant_publish(worker)

        database = rds.DatabaseInstance(
            self, "Database",
            engine=rds.DatabaseInstanceEngine.postgres(
                version=rds.PostgresEngineVersion.of("16", "16")),
            instance_type=ec2.InstanceType.of(
                ec2.InstanceClass.T4G, ec2.InstanceSize.MICRO),
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(
                subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS),
            credentials=rds.Credentials.from_generated_secret("appuser"),
            database_name="cloudvault",
            allocated_storage=20,
            storage_encrypted=True,
            removal_policy=RemovalPolicy.DESTROY,
            deletion_protection=False,
        )
        api_key = sm.Secret(
            self, "ApiKey",
            generate_secret_string=sm.SecretStringGenerator(
                password_length=40, exclude_punctuation=True))

        def db_field(name):
            return ecs.Secret.from_secrets_manager(database.secret, name)

        service = patterns.ApplicationLoadBalancedFargateService(
            self, "Api",
            cluster=ecs.Cluster(self, "Cluster", vpc=vpc),
            cpu=256,
            memory_limit_mib=512,
            desired_count=1,
            circuit_breaker=ecs.DeploymentCircuitBreaker(rollback=True),
            min_healthy_percent=100,
            task_image_options=patterns.ApplicationLoadBalancedTaskImageOptions(
                image=ecs.ContainerImage.from_asset(
                    "app", platform=assets.Platform.LINUX_AMD64),
                container_port=8000,
                environment={"BUCKET": bucket.bucket_name, "TABLE_NAME": table.table_name},
                secrets={
                    "DB_HOST": db_field("host"),
                    "DB_PORT": db_field("port"),
                    "DB_NAME": db_field("dbname"),
                    "DB_USER": db_field("username"),
                    "DB_PASSWORD": db_field("password"),
                    "API_KEY": ecs.Secret.from_secrets_manager(api_key),
                },
            ),
        )
        service.target_group.configure_health_check(path="/health")
        database.connections.allow_default_port_from(service.service)
        bucket.grant_put(service.task_definition.task_role)
        table.grant_read_data(service.task_definition.task_role)
        service.service.auto_scale_task_count(max_capacity=4).scale_on_cpu_utilization(
            "Cpu", target_utilization_percent=70)

        cdn = cf.Distribution(
            self, "Cdn",
            default_behavior=cf.BehaviorOptions(
                origin=origins.LoadBalancerV2Origin(
                    service.load_balancer,
                    protocol_policy=cf.OriginProtocolPolicy.HTTP_ONLY),
                viewer_protocol_policy=cf.ViewerProtocolPolicy.HTTPS_ONLY,
                allowed_methods=cf.AllowedMethods.ALLOW_ALL,
                cache_policy=cf.CachePolicy.CACHING_DISABLED,
                origin_request_policy=cf.OriginRequestPolicy.ALL_VIEWER,
            ),
        )

        alarm = cw.Alarm(
            self, "DlqAlarm",
            metric=dlq.metric_approximate_number_of_messages_visible(),
            threshold=1,
            evaluation_periods=1,
        )
        alarm.add_alarm_action(cw_actions.SnsAction(topic))

        CfnOutput(self, "ApiUrl", value=f"https://{cdn.domain_name}")
        CfnOutput(self, "ApiKeySecretArn", value=api_key.secret_arn)
