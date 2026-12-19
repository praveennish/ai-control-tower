output "url" {
  description = "The demo URL (UI at /, gateway at /v1, Grafana at /grafana/)."
  value       = "https://${local.hostname}"
}

output "instance_id" {
  value = aws_instance.stack.id
}

output "shell" {
  description = "Open a shell on the instance (no SSH; needs the Session Manager plugin)."
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.stack.id}"
}

output "boot_log" {
  description = "Follow the first boot."
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.stack.id} --document-name AWS-StartInteractiveCommand --parameters command='sudo tail -f /var/log/act-boot.log'"
}
