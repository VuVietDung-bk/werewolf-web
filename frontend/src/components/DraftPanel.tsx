import { useRequestIds } from '../useRequestIds'
import { useEffect, useRef, useState } from 'react'
import { api, jsonBody, type DraftTurn, type RoleCatalog, type Room } from '../api'
import { factionClass } from '../factions'
import { draftKey, readDraft, writeDraft } from './chat/drafts'
import RoleIcon from './RoleIcon'
import DistributionDialog from './roles/DistributionDialog'
import PoolPicker from './roles/PoolPicker'
import './roles/distribution.css'
import { useRoomDraftProgress } from './roles/DraftProgress'

type Preferences = { catalogVersion: number; mode: 'random' | 'draft'; candidates: string[] | null }
function preferencesFor(catalog: RoleCatalog, key: string): Preferences {
  try {
    const saved = JSON.parse(readDraft(key))
    if (
      saved.catalogVersion === catalog.catalog_version &&
      ['random', 'draft'].includes(saved.mode) &&
      (saved.candidates === null ||
        (Array.isArray(saved.candidates) &&
          saved.candidates.length <= 100 &&
          saved.candidates.every((id: unknown) => typeof id === 'string')))
    )
      return saved
  } catch {
    /* no compatible draft */
  }
  return {
    catalogVersion: catalog.catalog_version,
    mode: catalog.distribution_preferences?.mode ?? 'random',
    candidates: catalog.distribution_preferences?.candidate_role_ids ?? null,
  }
}

export default function DraftPanel({
  room,
  catalog,
  onRoomChanged,
}: {
  room: Room
  catalog: RoleCatalog
  onRoomChanged: () => Promise<void>
}) {
  const requestId = useRequestIds()
  const { status, error: draftError, refresh: reload } = useRoomDraftProgress()
  const key = draftKey(room.host_id, room.id, 'distribution')
  const [preferences, setPreferences] = useState<Preferences>(() => preferencesFor(catalog, key))
  const { mode, candidates } = preferences
  const setMode = (mode: Preferences['mode']) => setPreferences((current) => ({ ...current, mode }))
  const setCandidates = (candidates: string[] | null) =>
    setPreferences((current) => ({ ...current, candidates }))
  const [dialog, setDialog] = useState<'pool' | 'start' | null>(null)
  const [hostTurn, setHostTurn] = useState<DraftTurn | null>(null)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [progressView, setProgressView] = useState<'turns' | 'pool'>('turns')
  const mounted = useRef(false)
  const pending = useRef(false)
  const changed = useRef(onRoomChanged)
  changed.current = onRoomChanged
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  useEffect(() => {
    setPreferences(preferencesFor(catalog, key))
  }, [key, catalog.catalog_version])
  useEffect(() => {
    if (room.is_host && !catalog.locked && preferences.catalogVersion === catalog.catalog_version)
      writeDraft(key, JSON.stringify(preferences))
  }, [key, preferences, room.is_host, catalog.catalog_version, catalog.locked])

  const selected = [...new Set(candidates ?? catalog.roles.map((role) => role.id))].filter((id) =>
    catalog.roles.some((role) => role.id === id),
  )
  const total = catalog.roles.reduce((sum, role) => sum + role.quantity, 0)
  const configured = catalog.roles.filter((role) =>
    mode === 'random' ? role.quantity > 0 : selected.includes(role.id),
  )
  const canStart =
    room.status === 'closed' &&
    room.members.length >= 2 &&
    (mode === 'random' ? total === room.members.length : selected.length >= room.members.length)
  const currentTurn = status?.host_turns?.find((turn) => turn.turn_index === status.current_turn)
  const chosen = new Set(
    status?.host_turns?.flatMap((turn) => (turn.chosen_role_id ? [turn.chosen_role_id] : [])) ?? [],
  )
  const remaining = catalog.roles.filter(
    (role) => status?.candidate_role_ids?.includes(role.id) && !chosen.has(role.id),
  )
  const remainingCount = Math.max(
    0,
    (status?.candidate_role_ids?.length ?? 0) - (status?.completed ?? 0),
  )
  const byId = new Map(catalog.roles.map((role) => [role.id, role]))
  const playerName = (id: string) =>
    room.members.find((member) => member.user_id === id)?.display_name ?? 'Người chơi đã rời'
  const staleHostTurn = !!hostTurn && status?.current_turn !== hostTurn.turn_index

  async function run(action: () => Promise<unknown>, success: string): Promise<boolean> {
    if (pending.current) return false
    pending.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await action()
      if (!mounted.current) return true
      setNotice(success)
      try {
        await reload()
        await changed.current()
      } catch {
        if (mounted.current)
          setError('Đã lưu thao tác. Chưa tải lại được tiến độ; hãy bấm “Cập nhật lượt”.')
      }
      return true
    } catch (cause) {
      if (!mounted.current) return false
      setError(cause instanceof Error ? cause.message : 'Không thực hiện được.')
      // A response can be lost after commit. Reload actual state before offering another command.
      try {
        await reload()
        await changed.current()
      } catch {
        /* original error remains visible */
      }
      return false
    } finally {
      pending.current = false
      if (mounted.current) setBusy(false)
    }
  }
  async function savePreferences() {
    const payload = {
      mode,
      candidate_role_ids: selected,
      expected_catalog_version: catalog.catalog_version,
    }
    const command = requestId({ owner: room.host_id, room: room.id, preferences: payload })
    await api(`/api/rooms/${room.id}/role-library/preferences`, {
      method: 'PATCH',
      body: jsonBody({ ...payload, client_request_id: command.id }),
    })
    command.acknowledge()
  }
  async function distribute() {
    if (!canStart) return
    const path = mode === 'random' ? 'distribute-random' : 'draft/start'
    const saved = await run(
      async () => {
        await savePreferences()
        return api(`/api/rooms/${room.id}/roles/${path}`, {
          method: 'POST',
          ...(mode === 'draft' ? { body: jsonBody({ candidate_role_ids: selected }) } : {}),
        })
      },
      mode === 'random' ? 'Đã phát role cho mọi người.' : 'Đã xáo lượt và bắt đầu chọn role.',
    )
    if (saved && mounted.current) setDialog(null)
  }
  async function chooseForPlayer() {
    if (!hostTurn || staleHostTurn || !reason.trim()) return
    const saved = await run(
      () =>
        api(`/api/rooms/${room.id}/roles/draft/host-random`, {
          method: 'POST',
          body: jsonBody({ reason: reason.trim(), expected_turn_index: hostTurn.turn_index }),
        }),
      `Đã chọn ngẫu nhiên hộ ${playerName(hostTurn.user_id)}.`,
    )
    if (saved && mounted.current) {
      setHostTurn(null)
      setReason('')
    }
  }
  const feedback = (
    <>
      {(error || draftError) && (
        <p className="form-message" role="alert">
          {error || draftError}
        </p>
      )}
      {notice && (
        <p className="role-notice" role="status">
          {notice}
        </p>
      )}
    </>
  )
  return (
    <section className="draft-panel distribution-workspace" aria-labelledby="draft-title">
      <div className="role-heading">
        <div>
          <span className="eyebrow">PHÁT ROLE</span>
          <h3 id="draft-title">{catalog.locked ? 'Tiến độ chọn role' : 'Cách phát role'}</h3>
        </div>
        {catalog.distribution_mode === 'draft' && (
          <button
            type="button"
            className="button-secondary"
            disabled={busy}
            onClick={() =>
              void reload().catch((cause) =>
                setError(cause instanceof Error ? cause.message : 'Không tải được lượt.'),
              )
            }
          >
            Cập nhật lượt
          </button>
        )}
      </div>
      {room.is_host && !catalog.locked && (
        <>
          <button
            type="button"
            disabled={busy}
            onClick={() => void run(savePreferences, 'Đã lưu cách phát vào bộ phòng.')}
          >
            Lưu cách phát
          </button>
          <div className="distribution-modes" role="group" aria-label="Chọn cách phát role">
            <button
              type="button"
              disabled={busy}
              className={`distribution-mode ${mode === 'random' ? 'selected' : ''}`}
              aria-pressed={mode === 'random'}
              onClick={() => setMode('random')}
            >
              <strong>Phát ngẫu nhiên</strong>
              <span>Phát kín theo số bản của từng role.</span>
            </button>
            <button
              type="button"
              disabled={busy}
              className={`distribution-mode ${mode === 'draft' ? 'selected' : ''}`}
              aria-pressed={mode === 'draft'}
              onClick={() => setMode('draft')}
            >
              <strong>Chọn tối đa 3 role</strong>
              <span>Xáo lượt; mỗi role được nhận một lần từ kho.</span>
            </button>
          </div>
          <div className="distribution-summary" aria-label="Tóm tắt phát role">
            <span>
              <strong>
                {room.members.length}/{room.seat_limit}
              </strong>{' '}
              ghế có người
            </span>
            <span>
              <strong>{mode === 'random' ? total : selected.length}</strong>{' '}
              {mode === 'random' ? 'bản role' : 'role trong kho'}
            </span>
            <span>{room.status === 'open' ? 'Đăng ký đang mở' : 'Đã đóng đăng ký'}</span>
          </div>
          {mode === 'random' ? (
            <p>
              Số bản cần bằng số người chơi. <a href="#role/edit">Sửa số bản trong Bộ role</a>.
            </p>
          ) : (
            <p>
              Mỗi lượt mời tối đa 3 role còn lại; cuối kho có 1–2 thì chỉ hiện 1–2. Random rút từ
              toàn bộ kho, không giữ số ghế theo phe.
            </p>
          )}
          <div className="distribution-preview-heading">
            <h4>{mode === 'random' ? 'Các role sẽ được phát' : 'Kho ứng viên'}</h4>
            {mode === 'draft' && (
              <button type="button" onClick={() => setDialog('pool')}>
                Chọn kho role
              </button>
            )}
          </div>
          <ul className="distribution-role-preview" aria-label="Role đã cấu hình">
            {configured.map((role) => (
              <li key={role.id}>
                <RoleIcon role={role} roomId={room.id} size={32} />
                <span>{role.name}</span>
                <span className={`faction-badge ${factionClass(role.faction_label)}`}>
                  {role.faction_label}
                </span>
                {mode === 'random' && <small>×{role.quantity}</small>}
              </li>
            ))}
          </ul>
          {!configured.length && (
            <p>
              Chưa có role trong kho.{' '}
              {mode === 'random'
                ? 'Hãy tăng số bản trong Bộ role.'
                : 'Bấm “Chọn kho role” để thêm.'}
            </p>
          )}
          <div className="distribution-start-actions">
            {!canStart && (
              <p role="status">
                {room.status !== 'closed' ? (
                  <>
                    Đóng đăng ký trước khi phát. <a href="#management/room">Đến cài đặt phòng</a>.
                  </>
                ) : room.members.length < 2 ? (
                  'Cần ít nhất 2 người chơi.'
                ) : mode === 'random' ? (
                  `Cần ${room.members.length} bản role; hiện có ${total}.`
                ) : (
                  `Cần ít nhất ${room.members.length} role riêng; hiện có ${selected.length}.`
                )}
              </p>
            )}
            <button
              type="button"
              disabled={busy || !canStart}
              onClick={() => {
                setError('')
                setDialog('start')
              }}
            >
              {mode === 'random' ? 'Phát role ngẫu nhiên' : 'Xáo lượt và bắt đầu chọn role'}
            </button>
          </div>
        </>
      )}
      {catalog.distribution_mode === 'draft' && !status && <p role="status">Đang tải lượt chọn…</p>}
      {catalog.distribution_mode === 'draft' && status && (
        <div className="draft-progress">
          <div className="distribution-summary">
            <span>
              <strong>
                {status.completed}/{status.total}
              </strong>{' '}
              người đã nhận role
            </span>
            <span>
              <strong>{remainingCount}</strong> role còn trong kho
            </span>
            <span>
              {status.current_turn ? `Lượt ${status.current_turn}/${status.total}` : 'Đã hoàn tất'}
            </span>
          </div>
          {status.my_turn && (
            <p>
              Lượt của bạn:{' '}
              <strong>
                {status.my_turn}/{status.total}
              </strong>
              .
            </p>
          )}
          {status.my_offers && (
            <div className="draft-offers">
              <h4>{status.my_offers.length} role để chọn</h4>
              <div className="role-list">
                {status.my_offers.map((role) => (
                  <article
                    className={`role-card ${factionClass(role.faction_label)}`}
                    key={role.id}
                  >
                    <div className="role-card-heading">
                      <div className="role-title">
                        <RoleIcon role={role} roomId={room.id} />
                        <strong>{role.name}</strong>
                      </div>
                      <span className={`faction-badge ${factionClass(role.faction_label)}`}>
                        {role.faction_label}
                      </span>
                    </div>
                    <p>{role.description}</p>
                    <small>Tiên tri soi ra: {role.seer_result}</small>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void run(
                          () =>
                            api(`/api/rooms/${room.id}/roles/draft/choose`, {
                              method: 'POST',
                              body: jsonBody({ role_id: role.id }),
                            }),
                          `Bạn đã chọn ${role.name}.`,
                        )
                      }
                    >
                      Chọn role này
                    </button>
                  </article>
                ))}
              </div>
              <button
                type="button"
                className="button-secondary"
                disabled={busy}
                onClick={() =>
                  void run(
                    () =>
                      api(`/api/rooms/${room.id}/roles/draft/choose`, {
                        method: 'POST',
                        body: jsonBody({ choose_random: true }),
                      }),
                    'Đã chọn ngẫu nhiên từ kho role cho bạn.',
                  )
                }
              >
                Random từ kho role hợp lệ
              </button>
            </div>
          )}
          {!room.is_host && status.current_turn && !status.my_offers && (
            <p>
              {status.my_turn && status.my_turn < status.current_turn
                ? 'Bạn đã nhận role.'
                : 'Đang chờ đến lượt. Bạn có thể xem danh mục role hoặc quay lại Chat.'}
            </p>
          )}
          {room.is_host && status.host_turns && (
            <>
              {currentTurn && (
                <div className="distribution-current-turn">
                  <div>
                    <small>ĐANG CHỌN · LƯỢT {currentTurn.turn_index}</small>
                    <strong>{playerName(currentTurn.user_id)}</strong>
                    <span>Đang được mời {currentTurn.offers?.length ?? 0} role</span>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      setError('')
                      setHostTurn(currentTurn)
                      setReason('')
                    }}
                  >
                    Chọn ngẫu nhiên hộ
                  </button>
                </div>
              )}
              <div
                className="distribution-progress-tabs"
                role="group"
                aria-label="Xem tiến độ phát role"
              >
                <button
                  type="button"
                  aria-pressed={progressView === 'turns'}
                  onClick={() => setProgressView('turns')}
                >
                  Thứ tự chọn
                </button>
                <button
                  type="button"
                  aria-pressed={progressView === 'pool'}
                  onClick={() => setProgressView('pool')}
                >
                  Kho còn lại ({remaining.length})
                </button>
              </div>
              {progressView === 'turns' ? (
                <ol className="distribution-turns">
                  {status.host_turns.map((turn) => (
                    <li
                      key={turn.user_id}
                      data-current={turn.turn_index === status.current_turn || undefined}
                    >
                      <span>{turn.turn_index}.</span>
                      <strong>{playerName(turn.user_id)}</strong>
                      <span>
                        {turn.chosen_role_id
                          ? `Đã nhận · ${byId.get(turn.chosen_role_id)?.name ?? 'Role'}`
                          : turn.turn_index === status.current_turn
                            ? 'Đang chọn'
                            : 'Đang chờ'}
                      </span>
                    </li>
                  ))}
                </ol>
              ) : (
                <ul className="distribution-role-preview" aria-label="Kho role còn lại">
                  {remaining.map((role) => (
                    <li key={role.id}>
                      <RoleIcon role={role} roomId={room.id} size={32} />
                      <span>{role.name}</span>
                      <span className={`faction-badge ${factionClass(role.faction_label)}`}>
                        {role.faction_label}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </div>
      )}
      {!dialog && !hostTurn && feedback}
      {dialog === 'pool' && (
        <PoolPicker
          roomId={room.id}
          roles={catalog.roles}
          selected={selected}
          onClose={() => setDialog(null)}
          onApply={(ids) => {
            setCandidates(ids)
            setDialog(null)
          }}
        />
      )}
      {dialog === 'start' && (
        <DistributionDialog title="Bắt đầu phát role?" busy={busy} onClose={() => setDialog(null)}>
          <div className="distribution-dialog-body">
            <p>
              <strong>{mode === 'random' ? 'Phát ngẫu nhiên' : 'Chọn tối đa 3 role'}</strong> cho{' '}
              {room.members.length} người chơi.
            </p>
            <p>
              {mode === 'random'
                ? `${total} bản role sẽ được xáo và phát kín.`
                : `${selected.length} role trong kho; xáo thứ tự người chọn.`}
            </p>
            <p>Bộ role sẽ khóa cho ván này sau khi bắt đầu.</p>
            {feedback}
          </div>
          <footer>
            <button
              type="button"
              className="button-secondary"
              disabled={busy}
              onClick={() => setDialog(null)}
            >
              Hủy
            </button>
            <button type="button" disabled={busy || !canStart} onClick={() => void distribute()}>
              Xác nhận phát role
            </button>
          </footer>
        </DistributionDialog>
      )}
      {hostTurn && (
        <DistributionDialog
          title={`Random hộ ${playerName(hostTurn.user_id)}`}
          busy={busy}
          onClose={() => setHostTurn(null)}
        >
          <div className="distribution-dialog-body">
            <p>Lượt {hostTurn.turn_index} · rút từ toàn bộ kho còn lại.</p>
            <p>Role đang mời: {hostTurn.offers?.map((id) => byId.get(id)?.name).join(' · ')}</p>
            <label htmlFor="draft-host-reason">Lý do chọn hộ</label>
            <textarea
              id="draft-host-reason"
              value={reason}
              maxLength={1000}
              rows={3}
              disabled={busy}
              onChange={(event) => setReason(event.target.value)}
            />
            {staleHostTurn && (
              <p role="alert">Lượt này đã kết thúc. Đóng popup để kiểm tra lượt mới.</p>
            )}
            {feedback}
          </div>
          <footer>
            <button
              type="button"
              className="button-secondary"
              disabled={busy}
              onClick={() => setHostTurn(null)}
            >
              Hủy
            </button>
            <button
              type="button"
              disabled={busy || staleHostTurn || !reason.trim()}
              onClick={() => void chooseForPlayer()}
            >
              Xác nhận Random hộ
            </button>
          </footer>
        </DistributionDialog>
      )}
    </section>
  )
}
