output "state_bucket" {
  description = "Name of the state bucket; give it to the main stack with -backend-config"
  value       = aws_s3_bucket.state.id
}
