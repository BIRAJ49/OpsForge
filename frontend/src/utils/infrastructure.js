import { api, unwrap } from '../services/api'

export const AWS_CONNECTION = '/infrastructure/aws-connection'
export const PLAN_SUMMARY = '/infrastructure/plan-summary'

export const loadConnection = () => api.get(AWS_CONNECTION).then(unwrap)
export const loadPlan = async () => unwrap(await api.get(PLAN_SUMMARY)).plan
export const loadTemplates = () => api.get('/infrastructure/templates').then(unwrap)
