terraform {
  backend "azurerm" {
    key      = "dev/micro-boxes.tfstate"
    use_oidc = true
  }
}
