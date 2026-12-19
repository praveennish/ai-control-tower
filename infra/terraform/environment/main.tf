# Amazon Linux 2023, latest, from AWS's public parameter (no hard-coded AMI IDs).
data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

resource "aws_eip" "instance" {
  domain = "vpc"
  tags   = { Name = "act" }
}

locals {
  # sslip.io resolves 3-29-1-10.sslip.io to 3.29.1.10, so Caddy can get a real certificate without
  # a domain of our own (ADR-0013). The Elastic IP keeps the name stable across auto-stops.
  hostname = "${replace(aws_eip.instance.public_ip, ".", "-")}.sslip.io"
}

resource "aws_instance" "stack" {
  ami                    = data.aws_ssm_parameter.al2023.value
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.instance.id]
  iam_instance_profile   = aws_iam_instance_profile.instance.name

  # Auto-stop shuts the OS down; the instance then stops rather than terminates (L6).
  instance_initiated_shutdown_behavior = "stop"

  metadata_options {
    http_tokens                 = "required" # IMDSv2 only
    http_put_response_hop_limit = 1          # containers can't reach the instance's credentials
    http_endpoint               = "enabled"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.root_volume_gb
    encrypted             = true
    delete_on_termination = true
  }

  user_data = templatefile("${path.module}/cloud-init.sh.tftpl", {
    region          = var.region
    release         = var.release
    repository_url  = var.repository_url
    image_registry  = var.image_registry
    hostname        = local.hostname
    profile         = var.profile
    auto_stop_hours = var.auto_stop_hours
  })
  user_data_replace_on_change = true

  tags = { Name = "act-stack" }

  lifecycle {
    precondition {
      condition     = var.region == "me-central-1" || var.profile == "dev"
      error_message = "Anthropic profiles (test, demo) must run in me-central-1 (N8), so only in-region infrastructure ever holds the data."
    }
  }
}

resource "aws_eip_association" "instance" {
  instance_id   = aws_instance.stack.id
  allocation_id = aws_eip.instance.id
}

# Cost guardrail (L6): an account-wide monthly budget with email alarms. The first two budgets in
# an account are free.
resource "aws_budgets_budget" "monthly" {
  name         = "act-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.budget_monthly_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = [50, 80, 100]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.budget_email]
    }
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.budget_email]
  }
}
