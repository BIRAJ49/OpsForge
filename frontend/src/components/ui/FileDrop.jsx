import { FileCheck, UploadCloud } from 'lucide-react'
import { useState } from 'react'
import { fileSize } from '../../utils/format'
import './file-drop.css'

/**
 * Choose a file, or drop it anywhere on the area. `onChoose` gets the file, or undefined.
 * With `passOn` the file is handed over at once and the area is free for the next one.
 */
export function FileDrop({ label, prompt, hint, onChoose, passOn = false, ...input }) {
  const [file, setFile] = useState(null)
  const [over, setOver] = useState(false)

  function choose(event) {
    const chosen = event.target.files[0]
    if (passOn) event.target.value = ''
    else setFile(chosen || null)
    onChoose?.(chosen)
  }

  return (
    <div className="drop-area" data-over={over || undefined}>
      <input
        type="file" aria-label={label} onChange={choose}
        onDragEnter={() => setOver(true)} onDragLeave={() => setOver(false)} onDrop={() => setOver(false)} {...input}
      />
      {file ? <FileCheck size={26} aria-hidden="true" /> : <UploadCloud size={26} aria-hidden="true" />}
      <strong>{file ? file.name : prompt}</strong>
      <span>{file ? `${fileSize(file.size)}. Choose again to replace it.` : hint}</span>
    </div>
  )
}
