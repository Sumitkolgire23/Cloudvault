import aws_cdk as cdk
from infra.stack import CloudVaultStack

app = cdk.App()
CloudVaultStack(app, "CloudVault")
app.synth()
