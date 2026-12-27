const actions = new Map([
  ['create', 'create'], ['update', 'update'], ['delete', 'delete'],
  ['create,delete', 'replace'], ['delete,create', 'replace'],
  ['no-op', 'no-op'], ['read', 'read'],
])

export function summarizeTerraformPlan(document) {
  if (!document || !/^1\.\d{1,3}$/.test(document.format_version || '') ||
      !/^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?$/.test(document.terraform_version || '') ||
      !Array.isArray(document.resource_changes) || document.resource_changes.length > 1000 || document.errored) {
    throw new Error('Unsupported or failed Terraform plan')
  }
  const grouped = new Map()
  for (const resource of document.resource_changes) {
    const action = actions.get(resource.change?.actions?.join(','))
    if (!action || !/^[a-z][a-z0-9_]{0,89}$/.test(resource.type || '')) throw new Error('Invalid resource change')
    const key = `${resource.type}:${action}`
    const previous = grouped.get(key)
    grouped.set(key, { resource_type: resource.type, action, count: (previous?.count || 0) + 1 })
  }
  if (grouped.size > 200) throw new Error('Plan summary too large')
  return {
    format_version: document.format_version,
    terraform_version: document.terraform_version,
    changes: [...grouped.values()],
  }
}

export const regions = [
  'us-east-1', 'us-east-2', 'us-west-1', 'us-west-2', 'eu-west-1', 'eu-west-2',
  'eu-central-1', 'eu-north-1', 'ap-south-1', 'ap-southeast-1', 'ap-southeast-2', 'ap-northeast-1',
]
