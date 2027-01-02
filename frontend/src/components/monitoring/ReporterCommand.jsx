import { useId, useState } from 'react'
import { installCommand, installedIn, isNamespace, manifestAddress, publicApi, rememberNamespace, removeCommand } from '../../utils/reporter'
import { Button } from '../ui/Button'
import { CopyButton } from '../ui/CopyButton'
import { Field } from '../ui/Field'
import { Notice } from '../ui/Notice'
import { Snippet } from '../ui/Snippet'

/** A command for the cluster of the user. The app may run in another namespace there, so it can be changed. */
function Command({ label, suggested, build, onProblem, onNamespace, children }) {
  const id = useId()
  const [namespace, setNamespace] = useState(suggested)

  function change(event) {
    const chosen = event.target.value.trim()
    setNamespace(chosen)
    onNamespace?.(chosen)
  }

  return (
    <>
      <Field id={id} label="Namespace of the app in your cluster" hint={isNamespace(namespace) ? undefined : 'Small letters, digits and hyphens, for example my-shop.'}>
        <input id={id} className="forge-field font-mono" value={namespace} maxLength={63} autoComplete="off" spellCheck={false} onChange={change} />
      </Field>
      {isNamespace(namespace) && (
        <>
          <Snippet label={label} text={build(namespace)} onProblem={onProblem} />
          {children?.(namespace)}
        </>
      )}
    </>
  )
}

function Panel({ problem, dismiss, onDismiss, children }) {
  return (
    <div className="grid gap-4 rounded-md border border-slate-700 p-4">
      {children}
      {problem && <Notice tone="warning">{problem}</Notice>}
      <div><Button variant="secondary" onClick={onDismiss}>{dismiss}</Button></div>
    </div>
  )
}

function Token({ token, onProblem }) {
  return (
    <div className="grid gap-2">
      <p className="text-sm text-slate-300">The command asks for this token. Paste it there and press Enter. You see nothing while you paste.</p>
      <code aria-label="Reporter token" className="block break-all text-sm">{token}</code>
      <div><CopyButton text={token} variant="secondary" size="sm" done="Token copied" onProblem={onProblem}>Copy token</CopyButton></div>
      <p className="text-sm text-amber-200">Copy it now and keep it safe: it is not shown again.</p>
    </div>
  )
}

/** Shown once, right after the token was made. */
export function InstallReporter({ token, projectId, namespace, onDismiss }) {
  const [problem, setProblem] = useState('')
  return (
    <Panel problem={problem} dismiss="Hide command" onDismiss={onDismiss}>
      {publicApi().startsWith('https:') ? (
        <>
          <p className="text-sm text-slate-300">Run this in a terminal where <code>kubectl</code> reaches your cluster. It installs a small program that reports every minute. The first report appears here soon after. On Windows, use Git Bash or WSL.</p>
          <Command label="Install the reporter" suggested={namespace} build={(chosen) => installCommand(chosen, projectId)} onProblem={setProblem} onNamespace={(chosen) => rememberNamespace(projectId, chosen)}>
            {(chosen) => <p className="text-sm text-slate-400">The program can only list the pods of this namespace with their CPU and memory. <a className="text-link" href={manifestAddress(chosen)} target="_blank" rel="noreferrer">Read what it installs</a></p>}
          </Command>
        </>
      ) : <Notice tone="warning">A cluster can only report to an address that starts with https. Open OpsForge at such an address to get the command.</Notice>}
      <Token token={token} onProblem={setProblem} />
      <details className="text-sm">
        <summary className="cursor-pointer font-semibold text-slate-200">Send reports with your own program</summary>
        <p className="mt-3 text-slate-400">Send the JSON to <code>/api/monitoring/external/{projectId}/<wbr />snapshots</code> with this token as the bearer token.</p>
      </details>
    </Panel>
  )
}

/** After disconnecting, the program in the cluster is still there. */
export function RemoveReporter({ projectId, namespace, onDismiss }) {
  const [problem, setProblem] = useState('')
  return (
    <Panel problem={problem} dismiss="Done" onDismiss={onDismiss}>
      <p className="text-sm text-slate-300">OpsForge takes no more reports. If you installed the reporter with the command from here, remove it from your cluster as well. Use the namespace that you installed it in.</p>
      <Command label="Remove the reporter" suggested={installedIn(projectId) || namespace} build={removeCommand} onProblem={setProblem} />
    </Panel>
  )
}
