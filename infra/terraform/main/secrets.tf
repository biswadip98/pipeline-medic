# The Groq API key (D57). The secret is created EMPTY: the value is put in by a person
# from their own terminal, so it never appears in this code, the plan or the state:
#   aws secretsmanager put-secret-value --secret-id pipeline-medic/groq-api-key \
#     --secret-string "$GROQ_API_KEY" --profile pipeline-medic --region us-east-1
# Only the runtime's own IAM role will be allowed to read it (M8-3).

# AWS-managed key (aws/secretsmanager) instead of a customer key, which costs $1 a month
resource "aws_secretsmanager_secret" "groq_api_key" {
  name        = "pipeline-medic/groq-api-key"
  description = "Groq API key for the agent's model calls. Value set by hand, never by Terraform."

  # Deleted at once on destroy; the default 30-day wait would keep billing the secret
  recovery_window_in_days = 0
}
