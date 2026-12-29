import { useId } from 'react'
import { ListPlus, SendHorizontal, X } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { MESSAGE_LIMIT, PERIOD_SOURCES, SOURCES } from './chatbotContext'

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
function ContextChoices({ context, started, projects, files, disabled, onChange }) {
  const file = files.find(item => String(item.id) === context.fileId)
  const { source, projectId, recordId, lookback } = context
  const ProjectPart = started ? FixedProject : ProjectChoice
  return (
    <div className="opsmind-context">
      <ProjectPart context={context} projects={projects} files={files} file={file} disabled={disabled} onChange={onChange} />
      {(projectId || source !== 'configuration') && (
        <Choice label="Look at" value={source} disabled={disabled} onChange={value => onChange({ source: value, recordId: '' })}>
          {Object.entries(SOURCES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Choice>
      )}
      {recordId && <span className="opsmind-fixed">Record {recordId}</span>}
      {PERIOD_SOURCES.has(source) && (
        <Choice label="From the last" value={lookback} disabled={disabled} onChange={value => onChange({ lookback: Number(value) })}>
          {[15, 30, 60].map(minutes => <option key={minutes} value={minutes}>{minutes} minutes</option>)}
        </Choice>
      )}
    </div>
  )
}

function Queue({ messages, onRemove }) {
  return (
    <section className="opsmind-queue" aria-label="Queued questions">
      <p>Queued, sent one after the other</p>
      <ul className="custom-scrollbar">
        {messages.map(({ key, text }) => (
          <li key={key}>
            <span title={text}>{text}</span>
            <button type="button" aria-label={`Remove from the queue: ${text}`} onClick={() => onRemove(key)}><X size={16} aria-hidden="true" /></button>
          </li>
        ))}
      </ul>
    </section>
  )
}

export function Composer({ question, onQuestion, onSend, canSend, queues, queue, onDequeue, placeholder, hint, fieldRef, ...choices }) {
  const id = useId()
  const left = MESSAGE_LIMIT - question.length

  function submit(event) {
    event.preventDefault()
    if (canSend) onSend(question)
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
      <div className="opsmind-box">
        <label className="sr-only" htmlFor={id}>Your question</label>
        <textarea id={id} ref={fieldRef} rows={2} maxLength={MESSAGE_LIMIT} value={question} placeholder={placeholder}
          enterKeyHint="send" aria-describedby={`${id}-hint`}
          onChange={event => onQuestion(event.target.value)} onKeyDown={sendOnEnter} />
        <div className="opsmind-box-row">
          <ContextChoices {...choices} />
          <Button size="sm" type="submit" icon={queues ? ListPlus : SendHorizontal} disabled={!canSend}><span>{queues ? 'Queue' : 'Send'}</span></Button>
        </div>
      </div>
      {hint && <p className="opsmind-hint">{hint}</p>}
      <p className="opsmind-note" id={`${id}-hint`}>
        <span className="sr-only">Enter {queues ? 'queues your question' : 'sends'}, Shift and Enter start a new line. </span>
        {left < 200 && <>{left} characters left. </>}
        OpsMind can make mistakes. Check important answers, and never share passwords or keys.
      </p>
    </form>
  )
}
