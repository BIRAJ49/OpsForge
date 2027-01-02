import { useId, useState } from 'react'
import { ListPlus, Paperclip, SendHorizontal, X } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { fileSize } from '../../utils/format'
import { READ_BYTES } from './attachment'
import { FileName } from './FileName'
import { MESSAGE_LIMIT, PERIOD_SOURCES, sourcesFor } from './chatbotContext'

const projectLabel = project => (project.environment ? `${project.name} (${project.environment})` : project.name)

function Choice({ label, value, disabled, onChange, children }) {
  return (
    <label className="opsmind-choice">
      <span>{label}</span>
      <select value={value} disabled={disabled} onChange={event => onChange(event.target.value)}>{children}</select>
    </label>
  )
}

function ProjectChoice({ context, projects, files, file, disabled, onChange }) {
  const { projectId, fileId } = context
  const known = projects.some(project => String(project.id) === projectId)
  return (
    <>
      <Choice label="Project" value={projectId} disabled={disabled}
        onChange={value => onChange({ projectId: value, fileId: '', recordId: '' })}>
        <option value="">No project</option>
        {projectId && !known && <option value={projectId}>Project {projectId}</option>}
        {projects.map(project => <option key={project.id} value={project.id}>{projectLabel(project)}</option>)}
      </Choice>
      {projectId && (
        <Choice label="File" value={fileId} disabled={disabled} onChange={value => onChange({ fileId: value })}>
          <option value="">No file</option>
          {fileId && !file && <option value={fileId}>File {fileId}</option>}
          {files.map(item => <option key={item.id} value={item.id}>{item.file_path}</option>)}
        </Choice>
      )}
    </>
  )
}

function FixedProject({ context, projects, file }) {
  const project = projects.find(item => String(item.id) === context.projectId)
  if (!context.projectId) return null
  return (
    <p className="opsmind-fixed">
      <span className="sr-only">This conversation is about </span>
      {project ? projectLabel(project) : 'Project'}
      {context.fileId && <code>{file?.file_path || `File ${context.fileId}`}</code>}
    </p>
  )
}

/** What the next question is about. The project and file stay fixed once a conversation has started. */
function ContextChoices({ context, liveData, started, projects, files, disabled, onChange }) {
  const file = files.find(item => String(item.id) === context.fileId)
  const { source, projectId, recordId, lookback } = context
  const ProjectPart = started ? FixedProject : ProjectChoice
  return (
    <>
      <ProjectPart context={context} projects={projects} files={files} file={file} disabled={disabled} onChange={onChange} />
      {(projectId || source !== 'configuration') && (
        <Choice label="Look at" value={source} disabled={disabled} onChange={value => onChange({ source: value, recordId: '' })}>
          {sourcesFor(liveData, source).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Choice>
      )}
      {recordId && <span className="opsmind-fixed">Record {recordId}</span>}
      {PERIOD_SOURCES.has(source) && (
        <Choice label="From the last" value={lookback} disabled={disabled} onChange={value => onChange({ lookback: Number(value) })}>
          {[15, 30, 60].map(minutes => <option key={minutes} value={minutes}>{minutes} minutes</option>)}
        </Choice>
      )}
    </>
  )
}

function Queue({ messages, onRemove }) {
  return (
    <section className="opsmind-queue" aria-label="Queued questions">
      <p>Queued, sent one after the other</p>
      <ul className="custom-scrollbar">
        {messages.map(({ key, text, attachment }) => (
          <li key={key}>
            <span title={text}>{text}</span>
            {attachment && <FileName name={attachment.name} />}
            <button type="button" aria-label={`Remove from the queue: ${text}`} onClick={() => onRemove(key)}><X size={16} aria-hidden="true" /></button>
          </li>
        ))}
      </ul>
    </section>
  )
}

function AttachedFile({ file, onRemove }) {
  return (
    <div className="opsmind-attached">
      <FileName name={file.name} />
      <span>{file.shortened ? `The last ${fileSize(READ_BYTES)} of ${fileSize(file.size)}` : fileSize(file.size)}</span>
      <button type="button" aria-label={`Remove ${file.name}`} onClick={onRemove}><X size={16} aria-hidden="true" /></button>
    </div>
  )
}

function AttachButton({ onAttach }) {
  function choose(event) {
    const [chosen] = event.target.files
    // The same file can then be chosen again after it was removed.
    event.target.value = ''
    void onAttach(chosen)
  }

  return (
    <label className="opsmind-attach">
      <input className="sr-only" type="file" onChange={choose} />
      <Paperclip size={16} aria-hidden="true" /><span>Attach file</span>
    </label>
  )
}

/** Files can also be dropped on the message box, or pasted into it. */
function useFileDrop(onAttach) {
  const [over, setOver] = useState(false)
  const hasFile = data => data.types.includes('Files')

  return {
    'data-over': over || undefined,
    onDragOver(event) {
      if (!hasFile(event.dataTransfer)) return
      event.preventDefault()
      setOver(true)
    },
    onDragLeave: () => setOver(false),
    onDrop(event) {
      setOver(false)
      if (!hasFile(event.dataTransfer)) return
      event.preventDefault()
      void onAttach(event.dataTransfer.files[0])
    },
    onPaste({ clipboardData }) {
      // Text from an office program comes with a picture of itself. Then the text is meant.
      if (hasFile(clipboardData) && !clipboardData.types.includes('text/plain')) void onAttach(clipboardData.files[0])
    },
  }
}

export function Composer({ question, onQuestion, onSend, canSend, queues, queue, onDequeue, placeholder, hint, fieldRef, attachment, problem, onAttach, onDetach, ...choices }) {
  const id = useId()
  const drop = useFileDrop(onAttach)
  const left = MESSAGE_LIMIT - question.length

  function submit(event) {
    event.preventDefault()
    if (canSend) onSend()
  }

  function sendOnEnter(event) {
    if (event.key !== 'Enter' || event.shiftKey) return
    // While a word is being composed (229 in Safari), Enter only confirms that word.
    if (event.nativeEvent.isComposing || event.keyCode === 229) return
    submit(event)
  }

  return (
    <form className="opsmind-composer" onSubmit={submit}>
      {queue.length > 0 && <Queue messages={queue} onRemove={onDequeue} />}
      <div className="opsmind-box" {...drop}>
        {attachment && <AttachedFile file={attachment} onRemove={onDetach} />}
        <label className="sr-only" htmlFor={id}>Your question</label>
        <textarea id={id} ref={fieldRef} rows={2} maxLength={MESSAGE_LIMIT} value={question} placeholder={placeholder}
          enterKeyHint="send" aria-describedby={`${id}-hint`}
          onChange={event => onQuestion(event.target.value)} onKeyDown={sendOnEnter} />
        <div className="opsmind-box-row">
          <div className="opsmind-context">
            <AttachButton onAttach={onAttach} />
            <ContextChoices {...choices} />
          </div>
          <Button size="sm" type="submit" icon={queues ? ListPlus : SendHorizontal} disabled={!canSend}><span>{queues ? 'Queue' : 'Send'}</span></Button>
        </div>
      </div>
      {problem && <p className="opsmind-hint" role="alert">{problem}</p>}
      {hint && <p className="opsmind-hint">{hint}</p>}
      <p className="opsmind-note" id={`${id}-hint`}>
        <span className="sr-only">Enter {queues ? 'queues your question' : 'sends'}, Shift and Enter start a new line. </span>
        {left < 200 && <>{left} characters left. </>}
        OpsMind can make mistakes. Check important answers, and never share passwords or keys.
      </p>
    </form>
  )
}
