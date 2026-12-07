@description('Optional managed Durable backend. No orchestration state migrates from Azure Storage.')
param name string
param location string
param tags object = {}
@allowed(['Consumption', 'Dedicated'])
param sku string = 'Consumption'
@minValue(1)
@maxValue(3)
param capacity int = 1
param taskHubName string = 'document-processor'
param principalId string
param clientId string
param networkIsolation bool = false
param subnetId string = ''
param virtualNetworkId string = ''
@minLength(1)
param privateDnsZones array = ['privatelink.durabletask.io']

resource scheduler 'Microsoft.DurableTask/schedulers@2026-02-01' = {
  name: name
  location: location
  tags: tags
  properties: {
    ipAllowlist: networkIsolation ? [] : ['0.0.0.0/0']
    publicNetworkAccess: networkIsolation ? 'Disabled' : 'Enabled'
    sku: union({ name: sku }, sku == 'Dedicated' ? { capacity: capacity } : {})
  }
}

resource taskHub 'Microsoft.DurableTask/schedulers/taskHubs@2026-02-01' = {
  parent: scheduler
  name: taskHubName
  properties: {}
}

var contributorRole = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '0ad04412-c4d5-4796-b79c-f76d14c8d402')
resource workerAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(taskHub.id, principalId, contributorRole)
  scope: taskHub
  properties: {
    principalId: principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: contributorRole
  }
}

resource dnsZones 'Microsoft.Network/privateDnsZones@2024-06-01' = [for zone in privateDnsZones: if (networkIsolation) {
  name: zone
  location: 'global'
  tags: tags
}]

resource dnsLinks 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = [for (zone, i) in privateDnsZones: if (networkIsolation) {
  name: '${dnsZones[i].name}/${name}-link'
  location: 'global'
  tags: tags
  properties: {
    virtualNetwork: { id: virtualNetworkId }
    registrationEnabled: false
  }
}]

module privateEndpoint '../network/private-endpoint.bicep' = if (networkIsolation) {
  name: '${name}-private-endpoint'
  params: {
    name: '${name}-pe'
    location: location
    tags: tags
    subnetId: subnetId
    serviceId: scheduler.id
    groupIds: ['scheduler']
    dnsZoneIds: [for (zone, i) in privateDnsZones: dnsZones[i].id]
  }
}

output id string = scheduler.id
output endpoint string = scheduler.properties.endpoint
output taskHubName string = taskHub.name
output appSettings object = {
  AzureFunctionsJobHost__extensionBundle__version: '[4.32.0, 5.0.0)'
  AzureFunctionsJobHost__extensions__durableTask__hubName: taskHub.name
  AzureFunctionsJobHost__extensions__durableTask__storageProvider__type: 'azureManaged'
  AzureFunctionsJobHost__extensions__durableTask__storageProvider__connectionStringName: 'DURABLE_TASK_SCHEDULER_CONNECTION_STRING'
  DURABLE_TASK_SCHEDULER_CONNECTION_STRING: 'Endpoint=${scheduler.properties.endpoint};TaskHub=${taskHub.name};Authentication=ManagedIdentity;ClientID=${clientId}'
  TASKHUB_NAME: taskHub.name
}
