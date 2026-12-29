import { ArrowLeft, Download } from 'lucide-react'
import { useCallback, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { AskOpsMind } from '../components/AskOpsMind'
import { Button } from '../components/ui/Button'
import { CopyButton } from '../components/ui/CopyButton'
import { FileText } from '../components/ui/FileBrowser'
import { Notice } from '../components/ui/Notice'
import { PanelError, SkeletonText } from '../components/ui/PanelState'
import { useLoad } from '../hooks/useLoad'
import { api, apiErrorMessage, unwrap } from '../services/api'
import { downloadBlob } from '../utils/download'
import { fileTypeLabel } from '../utils/format'

export default function GeneratedFilePreview() {
  const { fileId } = useParams()
  const request = useCallback(async () => unwrap(await api.get(`/generated-files/${fileId}`)), [fileId])
  const { data: file, problem, retry } = useLoad(request, 'This file could not be loaded. Check your connection, then try again.')
  const [message, setMessage] = useState('')

  async function download() {
    setMessage('')
    try {
      const response = await api.get(`/generated-files/${fileId}/download`, { responseType: 'blob' })
      downloadBlob(response.data, file.file_name)
    } catch (error) {
      setMessage(apiErrorMessage(error, 'The file could not be downloaded. Try again in a moment.'))
    }
  }

  const allFiles = file?.project_id ? `/app/generated-files?project=${file.project_id}` : '/app/generated-files'
  return (
    <div className="grid min-w-0 gap-5">
      <header className="page-intro mb-0">
        <div>
          <Link to={allFiles} className="back-link"><ArrowLeft size={16} aria-hidden="true" />{file?.project_id ? 'All files of this project' : 'All projects'}</Link>
          <h1 className="page-title">{problem ? 'Generated file' : file?.file_path || <SkeletonText width="16rem" />}</h1>
          {file && <p className="page-description">{fileTypeLabel(file.file_type)}</p>}
        </div>
        {file && (
          <fieldset className="page-actions" aria-label="File actions">
            <AskOpsMind projectId={file.project_id} file={file.id} />
            <Button variant="secondary" icon={Download} onClick={download}>Download</Button>
            <CopyButton text={file.content || ''} onProblem={setMessage} />
          </fieldset>
        )}
      </header>
      {message && <Notice tone="error">{message}</Notice>}
      {problem
        ? <PanelError onRetry={retry}>{problem}</PanelError>
        : <div className="ruled-panel file-page"><FileText>{file && (file.content || '')}</FileText></div>}
    </div>
  )
}
