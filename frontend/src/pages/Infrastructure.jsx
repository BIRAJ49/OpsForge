import { CheckCircle2, Cloud, Cpu, Database, HardDrive, Layers3, Network, ShieldCheck, Terminal, TriangleAlert, Waypoints } from 'lucide-react'
import { useEffect, useState } from 'react'
import { StatusBadge } from '../components/ui/StatusBadge'
import { terraformModules } from '../data/mockData'
import { api, unwrap } from '../services/api'
import './infrastructure.css'

const resourceCount = 128
const compliantCount = 126
const services = [
  { name: 'VPC', Icon: Network },
  { name: 'EC2', Icon: Cpu },
  { name: 'S3', Icon: HardDrive },
  { name: 'IAM', Icon: ShieldCheck },
  { name: 'EKS', Icon: Layers3 },
  { name: 'RDS', Icon: Database },
  { name: 'Load balancer', Icon: Waypoints },
]
const planTotals = [
  { count: 4, label: 'To add' },
  { count: 2, label: 'To change' },
  { count: 0, label: 'To destroy' },
]
const planChanges = [
  { symbol: '+', resource: 'aws_eks_node_group.platform_gpu' },
  { symbol: '~', resource: 'aws_db_instance.payments' },
  { symbol: '+', resource: 'aws_cloudwatch_metric_alarm.db_pool' },
]

export default function Infrastructure() {
  const [templates, setTemplates] = useState(null)

  useEffect(() => {
    async function loadTemplates() {
      try {
        const data = unwrap(await api.get('/infrastructure/templates'))
        setTemplates(data.map((template) => ({
          name: template.name,
          resource: template.id,
          status: 'Active',
          cost: 'placeholder',
          content: template.content,
        })))
      } catch {
        setTemplates(null)
      }
    }
    void loadTemplates()
  }, [])

  const modules = templates ?? terraformModules
  const firstTemplate = templates?.[0]
  const templateContent = firstTemplate?.content

  return (
    <div className="infrastructure-page">
      <header className="page-intro">
        <div>
          <h1 className="page-title">Infrastructure</h1>
          <p className="page-description">Review Terraform templates and example AWS resources. Inventory and plan previews are illustrative.</p>
        </div>
      </header>

      <section className="infrastructure-overview" aria-labelledby="infrastructure-resource-title">
        <div className="infrastructure-health">
          <h2 id="infrastructure-resource-title"><Cloud size={17} aria-hidden="true" /> Example AWS inventory</h2>
          <p className="infrastructure-resource-total">{resourceCount}</p>
          <div className="infrastructure-meter" aria-hidden="true">
            <span style={{ width: `${(compliantCount / resourceCount) * 100}%` }} />
          </div>
          <p className="infrastructure-health-state"><CheckCircle2 size={14} aria-hidden="true" /> Example compliance</p>
          <p className="infrastructure-compliance">{compliantCount} of {resourceCount} resources compliant</p>
        </div>
        <div className="infrastructure-services">
          <div className="infrastructure-services-header">
            <h3>AWS services</h3>
            <p>Sample inventory</p>
          </div>
          <ul>
            {services.map(({ name, Icon }) => (
              <li key={name}>
                <Icon size={18} aria-hidden="true" />
                <span>{name}</span>
                <small>Active</small>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <div className="infrastructure-details">
        <section className="infrastructure-panel" aria-labelledby="infrastructure-modules-title">
          <header className="infrastructure-panel-header">
            <h2 id="infrastructure-modules-title">Terraform Modules</h2>
            <p>Managed infrastructure modules and monthly cost.</p>
          </header>
          <table className="infrastructure-table" aria-labelledby="infrastructure-modules-title">
            <thead>
              <tr>
                <th scope="col">Module</th>
                <th scope="col">Resource</th>
                <th scope="col">Status</th>
                <th scope="col">Cost</th>
              </tr>
            </thead>
            <tbody>
              {modules.map((module) => (
                <tr key={module.resource}>
                  <th scope="row">{module.name}</th>
                  <td>{module.resource}</td>
                  <td><StatusBadge status={module.status} /></td>
                  <td>{module.cost}</td>
                </tr>
              ))}
              {!modules.length && <tr><td colSpan={4}>No records found</td></tr>}
            </tbody>
          </table>
        </section>

        <section className="infrastructure-panel" aria-labelledby="infrastructure-preview-title">
          <header className="infrastructure-panel-header infrastructure-preview-header">
            <Terminal size={19} aria-hidden="true" />
            <div>
              <h2 id="infrastructure-preview-title">{templateContent ? 'Terraform Template Preview' : 'Terraform Plan Preview'}</h2>
              <p>{templateContent ? firstTemplate.name : 'Sample plan'}</p>
            </div>
          </header>
          {!templateContent && (
            <dl className="infrastructure-plan-totals">
              {planTotals.map(({ count, label }) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{count}</dd>
                </div>
              ))}
            </dl>
          )}
          <pre className="infrastructure-preview"><code>{templateContent || planChanges.map(({ symbol, resource }, index) => (
            <span key={resource} className={symbol === '+' ? 'infrastructure-add' : 'infrastructure-change'}>
              {symbol} {resource}{index < planChanges.length - 1 ? '\n' : ''}
            </span>
          ))}</code></pre>
          <div className="infrastructure-cost">
            <TriangleAlert size={17} aria-hidden="true" />
            <div>
              <h3>Cost warning <small>Sample estimate</small></h3>
              <p>Projected spend increases by $418/month after adding GPU node capacity and larger RDS storage.</p>
            </div>
          </div>
        </section>
      </div>
    </div>
  )
}
