locals {
  tags  = { project = var.name, data = "synthetic" }
  image = "${azurerm_container_registry.main.login_server}/${var.name}:${var.image_tag}"
  # Secret values are never in Terraform: they are set in Key Vault by an operator.
  secret_names = ["scoring-key", "analyst-key", "anthropic-api-key"]
}

data "azurerm_client_config" "current" {}

resource "azurerm_resource_group" "main" {
  name     = "rg-${var.name}"
  location = var.location
  tags     = local.tags
}

resource "azurerm_log_analytics_workspace" "main" {
  name                = "log-${var.name}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  retention_in_days   = 90
  tags                = local.tags
}

resource "azurerm_container_registry" "main" {
  name                = "cr${replace(var.name, "-", "")}${var.suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "Basic"
  admin_enabled       = false
  tags                = local.tags
}

resource "azurerm_key_vault" "main" {
  name                       = "kv-${var.suffix}-fraude"
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  purge_protection_enabled   = true
  soft_delete_retention_days = 30
  tags                       = local.tags
}

# One identity per application, each with only the secrets it needs.
resource "azurerm_user_assigned_identity" "app" {
  for_each            = toset(["api", "ui"])
  name                = "id-${var.name}-${each.key}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_role_assignment" "pull" {
  for_each             = azurerm_user_assigned_identity.app
  scope                = azurerm_container_registry.main.id
  role_definition_name = "AcrPull"
  principal_id         = each.value.principal_id
}

resource "azurerm_role_assignment" "secrets" {
  for_each = {
    "api-scoring-key"       = ["api", "scoring-key"]
    "api-analyst-key"       = ["api", "analyst-key"]
    "api-anthropic-api-key" = ["api", "anthropic-api-key"]
    "ui-analyst-key"        = ["ui", "analyst-key"]
  }
  scope                = "${azurerm_key_vault.main.id}/secrets/${each.value[1]}"
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.app[each.value[0]].principal_id
}

resource "azurerm_container_app_environment" "main" {
  name                       = "cae-${var.name}"
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  tags                       = local.tags
}

resource "azurerm_container_app" "api" {
  name                         = "ca-${var.name}-api"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app["api"].id]
  }

  registry {
    server   = azurerm_container_registry.main.login_server
    identity = azurerm_user_assigned_identity.app["api"].id
  }

  dynamic "secret" {
    for_each = local.secret_names
    content {
      name                = secret.value
      key_vault_secret_id = "${azurerm_key_vault.main.vault_uri}secrets/${secret.value}"
      identity            = azurerm_user_assigned_identity.app["api"].id
    }
  }

  # Reachable only from inside the environment, over HTTPS.
  ingress {
    external_enabled = false
    target_port      = 8000
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    # SQLite lives on the replica's ephemeral disk: a demonstration, one replica only.
    min_replicas = 1
    max_replicas = 1

    volume {
      name         = "data"
      storage_type = "EmptyDir"
    }

    init_container {
      name    = "pipeline"
      image   = local.image
      cpu     = 2
      memory  = "4Gi"
      command = ["sh", "-c", "copilote train && copilote gate && copilote bootstrap"]
      volume_mounts {
        name = "data"
        path = "/data"
      }
    }

    container {
      name   = "api"
      image  = local.image
      cpu    = 1
      memory = "2Gi"

      env {
        name        = "COPILOTE_SCORING_KEY"
        secret_name = "scoring-key"
      }
      env {
        name        = "COPILOTE_ANALYST_KEY"
        secret_name = "analyst-key"
      }
      env {
        name        = "ANTHROPIC_API_KEY"
        secret_name = "anthropic-api-key"
      }
      volume_mounts {
        name = "data"
        path = "/data"
      }
      liveness_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/health/live"
      }
      readiness_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/health/ready"
      }
    }
  }

  depends_on = [azurerm_role_assignment.pull, azurerm_role_assignment.secrets]
}

resource "azurerm_container_app" "ui" {
  name                         = "ca-${var.name}-ui"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app["ui"].id]
  }

  registry {
    server   = azurerm_container_registry.main.login_server
    identity = azurerm_user_assigned_identity.app["ui"].id
  }

  secret {
    name                = "analyst-key"
    key_vault_secret_id = "${azurerm_key_vault.main.vault_uri}secrets/analyst-key"
    identity            = azurerm_user_assigned_identity.app["ui"].id
  }

  ingress {
    external_enabled = true
    target_port      = 8501
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
    # The page has no sign-in of its own: restrict the network. See the operations document.
    dynamic "ip_security_restriction" {
      for_each = var.analyst_cidrs
      content {
        name             = "analysts-${ip_security_restriction.key}"
        action           = "Allow"
        ip_address_range = ip_security_restriction.value
      }
    }
  }

  template {
    min_replicas = 1
    max_replicas = 1

    container {
      name    = "ui"
      image   = local.image
      cpu     = 0.5
      memory  = "1Gi"
      command = ["sh", "-c", "streamlit run \"$(python -c 'import copilote.ui,os;print(os.path.dirname(copilote.ui.__file__))')/app.py\" --server.port 8501 --server.address 0.0.0.0 --server.headless true"]

      env {
        name  = "COPILOTE_API_URL"
        value = "https://${azurerm_container_app.api.ingress[0].fqdn}"
      }
      env {
        name        = "COPILOTE_ANALYST_KEY"
        secret_name = "analyst-key"
      }
    }
  }

  depends_on = [azurerm_role_assignment.pull, azurerm_role_assignment.secrets]
}

resource "azurerm_monitor_scheduled_query_rules_alert_v2" "investigation_failures" {
  name                 = "alert-${var.name}-errors"
  location             = azurerm_resource_group.main.location
  resource_group_name  = azurerm_resource_group.main.name
  scopes               = [azurerm_log_analytics_workspace.main.id]
  severity             = 2
  evaluation_frequency = "PT5M"
  window_duration      = "PT15M"
  tags                 = local.tags

  criteria {
    query                   = "ContainerAppConsoleLogs_CL | where Log_s has '\"level\": \"ERROR\"'"
    time_aggregation_method = "Count"
    operator                = "GreaterThan"
    threshold               = 5
  }
}
