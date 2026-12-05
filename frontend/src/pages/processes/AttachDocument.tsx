import { Paperclip } from 'lucide-react'
import { cn } from '../../lib/utils'
import { buttonStyles } from '../../components/ui'

/** Botão de anexar. Com `multiple`, aceita vários arquivos de uma vez; o chamador envia um a um. */
export function FilePicker({disabled, onFiles, label, variant = 'secondary', multiple = false}: {disabled: boolean;
  onFiles: (files: File[]) => void; label: string; variant?: 'primary' | 'secondary'; multiple?: boolean}) {
  return <label className={cn(buttonStyles(variant), disabled && 'pointer-events-none opacity-50')}>
    <Paperclip size={16} aria-hidden="true"/>{label}
    <input type="file" accept=".pdf,.txt,.md,.json" multiple={multiple} disabled={disabled} className="sr-only"
      onChange={e => {
        const files = Array.from(e.target.files || [])
        if (files.length) onFiles(files)
        e.target.value = ''
      }}/>
  </label>
}
