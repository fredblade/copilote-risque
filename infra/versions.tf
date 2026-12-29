terraform {
  required_version = ">= 1.9"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
  # Real use needs a remote, encrypted, access-controlled state backend (azurerm).
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}
