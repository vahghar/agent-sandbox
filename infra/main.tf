data "azurerm_resource_group" "this" {
  name = "rg-${local.name_prefix}"
}

resource "azurerm_resource_group" "networking" {
  name     = "rg-${local.name_prefix}-network"
  location = var.location
  tags     = local.common_tags
}

module "networking" {
  source = "./modules/networking"

  name_prefix         = local.name_prefix
  location            = azurerm_resource_group.networking.location
  resource_group_name = azurerm_resource_group.networking.name
  vnet_cidr           = var.vnet_cidr
  subnet_cidr         = var.subnet_cidr
  allowed_ssh_cidr    = var.allowed_ssh_cidr
  allowed_api_cidr    = var.allowed_api_cidr
  api_port            = var.api_port
  tags                = local.common_tags
}

module "virtual_machine" {
  source = "./modules/vm"

  name_prefix            = local.name_prefix
  location               = data.azurerm_resource_group.this.location
  resource_group_name    = data.azurerm_resource_group.this.name
  subnet_id              = module.networking.subnet_id
  public_ip_id           = module.networking.public_ip_id
  vm_size                = var.vm_size
  ssh_public_key         = var.ssh_public_key
  firecracker_version    = var.firecracker_version
  auto_shutdown_enabled  = var.auto_shutdown_enabled
  auto_shutdown_time     = var.auto_shutdown_time
  auto_shutdown_timezone = var.auto_shutdown_timezone
  tags                   = local.common_tags
}
