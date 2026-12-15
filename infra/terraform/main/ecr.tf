# Where the agent's container image is kept (M8-3 builds and pushes it)

resource "aws_ecr_repository" "agent" {
  name                 = var.ecr_repository_name
  image_tag_mutability = "IMMUTABLE" # a tag, once pushed, always means the same image
  force_delete         = true        # `terraform destroy` removes the images too

  image_scanning_configuration {
    scan_on_push = true
  }

  # AWS-owned key instead of a customer key, which costs $1 a month; the image holds no secret
  encryption_configuration {
    encryption_type = "AES256"
  }
}

# Old images cost storage, so only the newest three stay
resource "aws_ecr_lifecycle_policy" "agent" {
  repository = aws_ecr_repository.agent.name

  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 3 images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 3
      }
      action = { type = "expire" }
    }]
  })
}
