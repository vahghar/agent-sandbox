output "vnet_id" {
  description = "ID of the created Virtual Network."
  value       = azurerm_virtual_network.this.id
}

output "subnet_id" {
  description = "ID of the Firecracker host subnet."
  value       = azurerm_subnet.this.id
}

output "public_ip_id" {
  description = "ID of the host Public IP."
  value       = azurerm_public_ip.this.id
}

output "public_ip_address" {
  description = "Static IPv4 address of the host."
  value       = azurerm_public_ip.this.ip_address
}

output "nsg_id" {
  description = "ID of the Network Security Group."
  value       = azurerm_network_security_group.this.id
}
