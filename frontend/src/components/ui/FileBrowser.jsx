import { useState } from 'react'
import { SkeletonText } from './PanelState'
import { Path } from './Path'
import { SearchField } from './SearchField'
import './file-browser.css'

/** The text of a file. While it is on its way, `children` is undefined. */
export function FileText({ children }) {
  if (children === undefined) {
    return (
      <div className="file-text">
        <output className="sr-only">Loading file…</output>
        {['34%', '58%', '46%', '62%', '28%', '51%', '40%'].map((width) => <p key={width}><SkeletonText width={width} /></p>)}
      </div>
    )
  }
  return <pre className="file-text custom-scrollbar" tabIndex={0}><code>{children || 'This file is empty.'}</code></pre>
}

/**
 * The files of a project on one side, the chosen one on the other.
 * `groups` is a list of { name, files: [{ path, note }] }, `actions` belong to the chosen file.
 */
export function FileBrowser({ groups, selected, onSelect, actions, children }) {
  const [query, setQuery] = useState('')
  const wanted = query.trim().toLowerCase()
  const found = groups
    .map(({ name, files }) => ({ name, files: files.filter(({ path }) => path.toLowerCase().includes(wanted)) }))
    .filter(({ files }) => files.length)

  return (
    <div className="file-browser-frame">
      <div className="file-browser">
        <div className="file-browser-list">
          <SearchField label="Search files" value={query} onChange={setQuery} />
          <div className="file-browser-names choice-group custom-scrollbar">
            {found.map(({ name, files }) => (
              <section key={name || 'files'} aria-label={name}>
                {name && <h3>{name}</h3>}
                <ul>
                  {files.map(({ path, note }) => (
                    <li key={path}>
                      <button type="button" aria-pressed={path === selected} onClick={() => onSelect(path)}>
                        <span className="font-mono"><Path>{path}</Path></span>
                        {note && <small>{note}</small>}
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
            {!found.length && <p>No files match that search.</p>}
          </div>
        </div>
        <div className="file-browser-view">
          <div className="file-browser-bar">
            <h3 className="font-mono"><Path>{selected}</Path></h3>
            {actions}
          </div>
          {children}
        </div>
      </div>
    </div>
  )
}
