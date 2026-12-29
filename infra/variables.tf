variable "subscription_id" {
  type        = string
  description = "Azure subscription that receives the resources."
}

variable "location" {
  type    = string
  default = "canadacentral" # data residency in Canada
}

variable "name" {
  type    = string
  default = "copilote-risque"
}

variable "suffix" {
  type        = string
  description = "Short unique suffix for globally unique names (registry, vault)."
  validation {
    condition     = can(regex("^[a-z0-9]{3,8}$", var.suffix))
    error_message = "suffix must be 3 to 8 lowercase letters or digits."
  }
}

variable "image_tag" {
  type        = string
  description = "Tag of the image pushed to the registry, ideally the git commit SHA."
}

variable "analyst_cidrs" {
  type        = list(string)
  description = "Networks allowed to open the analyst page. No default: it must be a choice."
  validation {
    condition     = length(var.analyst_cidrs) > 0 && !contains(var.analyst_cidrs, "0.0.0.0/0")
    error_message = "List at least one network, and never the whole internet."
  }
}
