import { useEffect, useState } from 'react'
import { Plus } from 'lucide-react'
import { api, currentProfile, useData } from '../../lib/api'
import { newParty, partyFromServer, partyPayload, profileFromServer, profilePayload, withProfile, type PartyDraft,
  type ProfileDraft } from '../../lib/profile'
import type { PartySide } from '../../lib/types'
import type { Row } from '../../lib/utils'
import { Block, Button, Drawer, Notice } from '../../components/ui'
import { CaseFields, ClientCards, PartyFields, ProcessFields, TeamFields } from './profileFields'
import { fieldOf } from './NewRoomWizard'

const opposite = (side: PartySide): PartySide => side === 'Polo ativo' ? 'Polo passivo' : 'Polo ativo'

/** Gaveta "Editar ficha": as mesmas seções do assistente, sem etapas. Grava com PATCH da ficha, PUT das partes e PUT
 * da equipe. Com troca de polo do cliente, a parte cliente sai antes e volta depois: a API recusa a troca enquanto
 * a parte cliente estiver no polo antigo. */
export function EditProfile({item, roles, revision, today, section, refresh, close}: {item: Row; roles: Record<string, string[]>;
  revision: number; today: string; section?: string; refresh: () => void; close: () => void}) {
  const contracts = useData<Row[]>('/contracts', [], revision)
  const [profile, setProfile] = useState<ProfileDraft>(() => profileFromServer(item))
  const [parties, setParties] = useState<PartyDraft[]>(() => (item.declared_parties || []).map(partyFromServer))
  const [clientSide, setClientSide] = useState<PartySide | ''>(item.client?.side || '')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const path = '/processes/' + encodeURIComponent(item.id)
  const actor = currentProfile()

  // Abre a gaveta rolando até a seção pedida ("Equipe" para o menu, "Partes" para o painel).
  useEffect(() => {
    if (section) document.getElementById('ficha-' + section)?.scrollIntoView({block: 'start'})
  }, [section])

  const patchProfile = (patch: Partial<ProfileDraft>) => setProfile(p => withProfile(p, patch))
  const patchParty = (key: string, patch: Partial<PartyDraft>) =>
    setParties(list => list.map(p => p.key === key ? {...p, ...patch} : p))

  /** Polo do cliente: a parte cliente segue o polo escolhido; a outra parte, que está no mesmo polo, vai para o oposto. */
  function chooseClient(side: PartySide) {
    setClientSide(side)
    setParties(list => list.map(p => p.client ? {...p, side}
      : p.side === side ? {...p, side: opposite(side), client: false} : p))
  }

  async function save() {
    setSaving(true)
    setError('')
    setErrors({})
    const named = parties.filter(p => p.name.trim())
    const originalSide = item.client?.side || ''
    const sideChanged = clientSide !== originalSide
    const hadClients = (item.declared_parties || []).some((p: Row) => p.client)
    try {
      // Equipe antes da ficha: o responsável precisa estar na equipe quando a ficha é validada.
      await api(path + '/members', {members: profile.members}, 'PUT')
      if (sideChanged && hadClients) {
        await api(path + '/parties', {parties: named.map(p => partyPayload({...p, client: false}))}, 'PUT')
      }
      await api(path, {profile: profilePayload(profile), secret: profile.secret,
        ...(sideChanged ? {client_side: clientSide || null} : {})}, 'PATCH')
      await api(path + '/parties', {parties: named.map(partyPayload)}, 'PUT')
      refresh()
      close()
    } catch (failure) {
      const message = (failure as Error).message
      const field = fieldOf(message)
      if (field) setErrors({[field.key]: message})
      setError(message)
    } finally {
      setSaving(false)
    }
  }

  return <Drawer title="Editar ficha" close={close} width="max-w-[680px]">
    <div className="space-y-10 pb-24">
      {error && <Notice tone="danger" role="alert">{error}</Notice>}
      <div id="ficha-processo">
        <Block title="Processo">
          <p className="text-sm text-mute">Número CNJ: <span className="font-mono text-ink">{item.number || 'sem número'}</span>
            {' '}· não muda depois de criada a sala.</p>
          <ProcessFields draft={profile} set={patchProfile} today={today} errors={errors} id="edit-process"/>
        </Block>
      </div>
      <div id="ficha-partes">
        <Block title="Partes">
          <ClientCards value={clientSide} onChange={chooseClient} error={errors.clientSide}/>
          {parties.map(p => <PartyFields key={p.key} party={p} id={`edit-party-${p.key}`} clientSide={clientSide}
            editableSide error={errors[p.key]} onChange={patch => patchParty(p.key, patch)}
            onRemove={() => setParties(list => list.filter(x => x.key !== p.key))}/>)}
          <Button size="sm" variant="secondary" disabled={parties.length >= 20}
            onClick={() => setParties(list => [...list, newParty(clientSide || 'Polo passivo')])}>
            <Plus size={14} aria-hidden="true"/>Adicionar parte</Button>
        </Block>
      </div>
      <div id="ficha-caso">
        <Block title="Caso">
          <CaseFields draft={profile} set={patchProfile} errors={errors} id="edit-case" contracts={contracts}/>
        </Block>
      </div>
      <div id="ficha-equipe">
        <Block title="Equipe">
          <TeamFields draft={profile} set={patchProfile} roles={roles} creator={actor} id="edit-team"/>
          {errors.owner && <p className="text-xs font-medium text-danger">{errors.owner}</p>}
        </Block>
      </div>
      <footer className="sticky bottom-0 -mx-6 -mb-6 flex items-center justify-end gap-2 border-t border-line bg-paper px-6 py-4">
        <Button variant="secondary" disabled={saving} onClick={close}>Cancelar</Button>
        <Button variant="primary" disabled={saving} onClick={save}>{saving ? 'Salvando…' : 'Salvar ficha'}</Button>
      </footer>
    </div>
  </Drawer>
}
