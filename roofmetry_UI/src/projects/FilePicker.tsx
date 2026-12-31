import { useEffect, useId, useState, type DragEvent } from 'react'
import { Icon } from '../components/Icon.tsx'

interface Props {
  file: File | null
  disabled: boolean
  onChoose: (file: File) => void
}

const megabytes = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(1)} MB`

/** Choose a file or drop it. What fits is decided by the server, from the file's content. */
export function FilePicker({ file, disabled, onChoose }: Props) {
  const id = useId()
  const [over, setOver] = useState(false)
  const [preview, setPreview] = useState<string | null>(null)
  const [size, setSize] = useState<string | null>(null)

  useEffect(() => {
    setSize(null)
    if (!file) return setPreview(null)
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  function drop(event: DragEvent) {
    event.preventDefault()
    setOver(false)
    const dropped = event.dataTransfer.files[0]
    if (dropped && !disabled) onChoose(dropped)
  }

  return (
    <div
      className={over ? 'file-picker over' : 'file-picker'}
      onDragOver={(event) => {
        event.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={drop}
    >
      <div className="file-view">
        {preview && (
          // A PDF, DXF or TIFF has no preview in the browser; then only the name is shown.
          <img
            key={preview}
            src={preview}
            alt="The chosen file"
            onLoad={(e) => {
              const { naturalWidth: w, naturalHeight: h } = e.currentTarget
              setSize(`${w.toLocaleString('en-US')} × ${h.toLocaleString('en-US')} pixels`)
            }}
            onError={() => setPreview(null)}
          />
        )}
        {!preview && (
          <p>
            <Icon name={file ? 'drawing' : 'upload'} size={36} />
            {file ? 'No preview for this kind of file' : 'Drop a photo or drawing here'}
          </p>
        )}
      </div>
      <div className="file-line">
        <div>
          <p className="strong" id={`${id}-name`}>
            {file ? file.name : 'No file chosen'}
          </p>
          <p className="soft">
            {file ? (size ?? megabytes(file.size)) : 'PDF, DXF, PNG, JPEG, WebP or TIFF, up to 40 MB'}
          </p>
        </div>
        <label className={disabled ? 'button plain off' : 'button plain'}>
          <Icon name="upload" />
          {file ? 'Choose another file' : 'Choose a file'}
          <input
            type="file"
            className="hidden"
            aria-describedby={`${id}-name`}
            accept=".pdf,.dxf,.png,.jpg,.jpeg,.webp,.tif,.tiff"
            disabled={disabled}
            onChange={(e) => {
              const chosen = e.target.files?.[0]
              if (chosen) onChoose(chosen)
              e.target.value = '' // so the same file can be chosen again after a change
            }}
          />
        </label>
      </div>
    </div>
  )
}
