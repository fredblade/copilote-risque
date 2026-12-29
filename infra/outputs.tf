output "analyst_page" {
  value = "https://${azurerm_container_app.ui.ingress[0].fqdn}"
}

output "registry" {
  value = azurerm_container_registry.main.login_server
}

output "key_vault" {
  value = azurerm_key_vault.main.name
}
