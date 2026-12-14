targetScope = 'resourceGroup'

param location string = resourceGroup().location
param vmSize string = 'Standard_D2as_v5'
param ubuntuVersion string = '24.04.202612110'
param administratorUsername string = 'scoutadmin'
@description('An OpenSSH public key. Management uses Azure VM Run Command.')
param administratorPublicKey string

var tags = {
  application: 'talent-market-scout'
  purpose: 'assessment-demo'
}

resource firewall 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'scout-web'
  location: location
  tags: tags
  properties: {
    securityRules: [
      {
        name: 'allow-public-web'
        properties: {
          priority: 100
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourcePortRange: '*'
          destinationPortRanges: ['80', '443']
          sourceAddressPrefix: 'Internet'
          destinationAddressPrefix: '*'
        }
      }
    ]
  }
}

resource network 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'scout-network'
  location: location
  tags: tags
  properties: {
    addressSpace: {
      addressPrefixes: ['10.86.0.0/24']
    }
    subnets: [
      {
        name: 'workspace'
        properties: {
          addressPrefix: '10.86.0.0/26'
          defaultOutboundAccess: false
        }
      }
    ]
  }
}

resource publicIp 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'scout-public'
  location: location
  tags: tags
  sku: {
    name: 'Standard'
  }
  properties: {
    publicIPAllocationMethod: 'Static'
    publicIPAddressVersion: 'IPv4'
    dnsSettings: {
      domainNameLabel: 'talent-scout-${uniqueString(resourceGroup().id)}'
    }
  }
}

resource nic 'Microsoft.Network/networkInterfaces@2024-05-01' = {
  name: 'scout-nic'
  location: location
  tags: tags
  properties: {
    networkSecurityGroup: { id: firewall.id }
    ipConfigurations: [
      {
        name: 'primary'
        properties: {
          privateIPAllocationMethod: 'Dynamic'
          subnet: { id: network.properties.subnets[0].id }
          publicIPAddress: { id: publicIp.id }
        }
      }
    ]
  }
}

resource vm 'Microsoft.Compute/virtualMachines@2024-11-01' = {
  name: 'talent-scout'
  location: location
  tags: tags
  properties: {
    hardwareProfile: { vmSize: vmSize }
    storageProfile: {
      imageReference: {
        publisher: 'Canonical'
        offer: 'ubuntu-24_04-lts'
        sku: 'server'
        version: ubuntuVersion
      }
      osDisk: {
        name: 'scout-os'
        createOption: 'FromImage'
        diskSizeGB: 64
        deleteOption: 'Delete'
        managedDisk: { storageAccountType: 'StandardSSD_LRS' }
      }
    }
    osProfile: {
      computerName: 'talent-scout'
      adminUsername: administratorUsername
      linuxConfiguration: {
        disablePasswordAuthentication: true
        provisionVMAgent: true
        ssh: {
          publicKeys: [
            {
              path: '/home/${administratorUsername}/.ssh/authorized_keys'
              keyData: administratorPublicKey
            }
          ]
        }
      }
    }
    securityProfile: {
      securityType: 'TrustedLaunch'
      uefiSettings: {
        secureBootEnabled: true
        vTpmEnabled: true
      }
    }
    networkProfile: {
      networkInterfaces: [{ id: nic.id }]
    }
  }
}

output hostname string = publicIp.properties.dnsSettings.fqdn
output vmName string = vm.name
