# A small VPC with one public subnet: no NAT gateway, no load balancer (ADR-0016).
data "aws_availability_zones" "available" {
  state = "available"
}

resource "aws_vpc" "main" {
  cidr_block           = "10.40.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "act" }
}

# The default security group allows nothing, so nothing can use it by accident.
resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.main.id
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "act" }
}

resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = "10.40.1.0/24"
  availability_zone       = data.aws_availability_zones.available.names[0]
  map_public_ip_on_launch = false # the instance gets an Elastic IP instead
  tags                    = { Name = "act-public" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
  tags = { Name = "act-public" }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

# Caddy is the only public listener (ADR-0013). No port 22: shell access is SSM Session Manager
# only (ADR-0019).
resource "aws_security_group" "instance" {
  name        = "act-instance"
  description = "Public HTTPS (and HTTP for certificates and redirects) only; no SSH"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "https" {
  for_each          = toset(var.public_cidrs)
  security_group_id = aws_security_group.instance.id
  description       = "HTTPS to Caddy"
  cidr_ipv4         = each.value
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_ingress_rule" "http" {
  for_each          = toset(var.public_cidrs)
  security_group_id = aws_security_group.instance.id
  description       = "HTTP for the Let's Encrypt challenge and the redirect to HTTPS"
  cidr_ipv4         = each.value
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

# Outbound HTTPS only: image pulls (GHCR), SSM, Let's Encrypt and, in test and demo, the Anthropic
# API. DNS and time use the VPC's link-local services, which security groups don't filter.
resource "aws_vpc_security_group_egress_rule" "https_out" {
  security_group_id = aws_security_group.instance.id
  description       = "Outbound HTTPS only"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}
