data "aws_iam_policy_document" "assume_ec2" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "instance" {
  name               = "act-instance"
  assume_role_policy = data.aws_iam_policy_document.assume_ec2.json
}

# SSM Session Manager instead of SSH (ADR-0019).
resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.instance.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_caller_identity" "current" {}

# The instance may read the runtime secrets under /act/runtime/ and nothing else: not the demo
# passwords under /act/demo/, which are for people (ADR-0022).
data "aws_iam_policy_document" "read_runtime_secrets" {
  statement {
    actions = ["ssm:GetParametersByPath", "ssm:GetParameters", "ssm:GetParameter"]
    resources = [
      "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter/act/runtime",
      "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter/act/runtime/*",
    ]
  }
  statement {
    actions   = ["kms:Decrypt"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.region}.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "read_runtime_secrets" {
  name   = "read-runtime-secrets"
  role   = aws_iam_role.instance.id
  policy = data.aws_iam_policy_document.read_runtime_secrets.json
}

resource "aws_iam_instance_profile" "instance" {
  name = "act-instance"
  role = aws_iam_role.instance.name
}
