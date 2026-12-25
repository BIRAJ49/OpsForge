import { ArrowLeft, Bot, CheckCircle2, Copy, Download, FileCode2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { Badge } from '../components/ui/Badge'
import { Button, ButtonLink } from '../components/ui/Button'
import { Card, CardContent, CardHeader } from '../components/ui/Card'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { downloadBlob } from '../utils/download'

export default function GeneratedFilePreview() {
  const { fileId } = useParams()
  const [file, setFile] = useState(null)
  const [message, setMessage] = useState('')
  const [copied, setCopied] = useState(false)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    async function loadFile() {
      setLoading(true)
      setMessage('')
      try {
        setFile(unwrap(await api.get(`/generated-files/${fileId}`)))
      } catch (error) {
        setMessage(apiErrorMessage(error, 'Could not load generated file'))
      } finally {
        setLoading(false)
      }
    }
    void loadFile()
  }, [fileId])

  async function copyFile() {
    try {
      await navigator.clipboard.writeText(file?.content || '')
      setMessage('')
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1800)
    } catch {
      setMessage('Could not copy file content')
    }
  }

  async function downloadFile() {
    try {
      const response = await api.get(`/generated-files/${fileId}/download`, { responseType: 'blob' })
      downloadBlob(response.data, file?.file_name || 'generated-file.txt')
    } catch (error) {
      setMessage(apiErrorMessage(error, 'Could not download file'))
    }
  }

  return (
    <div className="min-w-0 space-y-5">
      <fieldset className="file-actions" aria-label="File preview actions">
        <ButtonLink to="/app/generated-files" className="file-action file-actions-wide sm:mr-auto" variant="secondary" icon={ArrowLeft}>Back to files</ButtonLink>
        {file && <ButtonLink to={`/app/opsmind?project=${file.project_id}&file=${file.id}`} className="file-action" variant="secondary" icon={Bot}>Ask OpsMind</ButtonLink>}
        <Button className="file-action" variant="secondary" icon={Download} onClick={downloadFile} disabled={!file}>Download</Button>
        <Button className="file-action" icon={copied ? CheckCircle2 : Copy} onClick={copyFile} disabled={!file}>
          <span aria-live="polite">{copied ? 'Copied' : 'Copy'}</span>
        </Button>
      </fieldset>

      <Card className="[overflow-wrap:anywhere]">
        <CardHeader heading="h1"
          title={file?.file_path || 'Generated File Preview'}
          description="Isolated preview for this generated DevOps file."
          action={file ? <Badge tone="purple">{file.file_type}</Badge> : null}
        />
        <CardContent>
          {message ? <div role="alert" className="mb-4 rounded-md border border-cyan-400/30 bg-cyan-400/10 p-3 text-sm text-cyan-100">{message}</div> : null}
          {loading ? (
            <div className="py-10 text-center text-sm text-slate-400">Loading generated file...</div>
          ) : file ? (
            <div className="overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
              <div className="flex items-center gap-3 border-b border-slate-800 px-4 py-3">
                <FileCode2 className="h-4 w-4 text-cyan-300" />
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-slate-100">{file.file_name}</p>
                  <p className="truncate text-xs text-slate-500">{file.file_path}</p>
                </div>
              </div>
              <pre className="max-h-[65svh] min-h-48 overflow-auto p-4 text-xs leading-5 text-slate-300"><code>{file.content}</code></pre>
            </div>
          ) : (
            <div className="py-10 text-center text-sm text-slate-400">Generated file not found.</div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
