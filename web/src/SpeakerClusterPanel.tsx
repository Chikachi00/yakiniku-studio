import { useEffect, useState } from 'react'
import { Play, Sparkles, Users, X } from 'lucide-react'
import { StudioSelect } from './components/StudioSelect'

type SampleCue = {
  id: string
  start_ms: number
  end_ms: number
  ja: string
  zh: string
  score: number
}

type SpeakerGroup = {
  cluster: string
  count: number
  median_f0_hz: number | null
  cue_ids: string[]
  sample_cues: SampleCue[]
}

type ClusterAssignment = {
  cluster: string
  score: number
  low_confidence: boolean
  f0_hz: number | null
}

type ClusterData = {
  speakers_requested?: number
  generated_at?: string
  groups: SpeakerGroup[]
  assignments: Record<string, ClusterAssignment>
  low_confidence_count: number
}

export function SpeakerClusterPanel({
  projectId,
  existingSpeakers,
  format,
  onListen,
  onJump,
  onApplyMapping,
  onClose,
}: {
  projectId: string
  existingSpeakers: string[]
  format: (ms: number, fractions?: boolean) => string
  onListen: (start: number, end: number) => void
  onJump: (cueId: string) => void
  onApplyMapping: (
    assignments: Record<string, ClusterAssignment>,
    mapping: Record<string, string>,
    options: { overwriteExisting: boolean; skipLowConfidence: boolean },
  ) => number
  onClose: () => void
}) {
  const [speakers, setSpeakers] = useState(2)
  const [data, setData] = useState<ClusterData | null>(null)
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [overwriteExisting, setOverwriteExisting] = useState(false)
  const [skipLowConfidence, setSkipLowConfidence] = useState(false)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')

  useEffect(() => {
    let active = true
    async function load() {
      try {
        const resp = await fetch(`/api/projects/${projectId}/speaker-clusters`)
        if (!resp.ok || !active) return
        const payload = await resp.json() as ClusterData
        if (!active) return
        if (payload.groups?.length) {
          setData(payload)
          if (payload.speakers_requested) setSpeakers(payload.speakers_requested)
        }
      } catch {
        // Ignore initial cache load failure
      }
    }
    void load()
    return () => { active = false }
  }, [projectId])

  async function runClustering() {
    setRunning(true)
    setError('')
    setStatus('')
    try {
      const resp = await fetch(`/api/projects/${projectId}/speaker-clusters`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ speakers }),
      })
      const payload = await resp.json().catch(() => ({}))
      if (!resp.ok) {
        throw new Error(typeof payload.detail === 'string' ? payload.detail : '生成候选分组失败。')
      }
      setData(payload as ClusterData)
      setStatus(`已按 ${speakers} 人完成候选分组，请回听代表句并填写角色名`)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setRunning(false)
    }
  }

  function apply() {
    if (!data?.groups.length) return
    const cleaned: Record<string, string> = {}
    for (const group of data.groups) {
      const name = (mapping[group.cluster] || '').trim()
      if (name) cleaned[group.cluster] = name
    }
    if (!Object.keys(cleaned).length) {
      setError('请先为至少一个候选分组输入角色名。')
      return
    }
    setError('')
    const updated = onApplyMapping(data.assignments, cleaned, { overwriteExisting, skipLowConfidence })
    setStatus(updated > 0
      ? `已批量写入 ${updated} 条字幕角色（点击顶部「保存」落盘）`
      : '没有需要更新的字幕（可能均已标注角色，可取消勾选「仅填充空白角色」后重试）')
  }

  const hasMapping = Boolean(data?.groups.some((g) => (mapping[g.cluster] || '').trim()))

  return <section className="speaker-cluster-panel" aria-label="说话人聚类辅助">
    <div className="manga-search-head">
      <div className="manga-search-title">
        <Users size={16}/>
        <h2>说话人候选分组（离线声学辅助）</h2>
        <span className="episode-editor-note">先回听每组代表句确认说话人，再一键批量映射角色名；不会自动覆盖已有标注</span>
      </div>
      <button type="button" className="icon" aria-label="关闭说话人分组" onClick={onClose}><X size={16}/></button>
    </div>

    <div className="speaker-cluster-bar">
      <div className="speaker-cluster-count studio-inline-select">
        <span>预估说话人数</span>
        <StudioSelect
          ariaLabel="预估说话人数"
          value={String(speakers)}
          disabled={running}
          options={[
            { value: '2', label: '2 人（推荐先试两人广播剧）' },
            { value: '3', label: '3 人' },
            { value: '4', label: '4 人' },
          ]}
          onChange={(val) => setSpeakers(Number(val))}
        />
      </div>
      <button type="button" className="secondary" disabled={running} onClick={() => void runClustering()}>
        <Sparkles size={14}/> {running ? '正在分析声学特征...' : data?.groups.length ? '重新生成候选分组' : '生成候选分组'}
      </button>
      {data && data.low_confidence_count > 0 && (
        <span className="episode-editor-note">含 {data.low_confidence_count} 条低置信短句，建议回听复核</span>
      )}
    </div>

    {error && <p className="form-error" role="alert">{error}</p>}
    {status && <p className="share-duration" role="status">{status}</p>}

    {data?.groups.length ? <>
      <div className="speaker-cluster-grid">
        {data.groups.map((group) => <div key={group.cluster} className="speaker-cluster-card">
          <div className="speaker-cluster-card-head">
            <strong>{group.cluster}</strong>
            <span>{group.count} 句{group.median_f0_hz ? ` · 中位基频 ${group.median_f0_hz} Hz` : ''}</span>
          </div>
          <label className="speaker-cluster-input">
            <span>映射角色名</span>
            <input
              type="text"
              list="cluster-existing-speakers"
              maxLength={60}
              placeholder={`输入 ${group.cluster} 的角色名`}
              value={mapping[group.cluster] || ''}
              onChange={(e) => setMapping((prev) => ({ ...prev, [group.cluster]: e.target.value }))}
            />
          </label>
          <div className="speaker-sample-list">
            {group.sample_cues.map((sample) => <div key={sample.id} className="speaker-sample-item">
              <button type="button" className="mini" onClick={() => onListen(sample.start_ms, sample.end_ms)}>
                <Play size={11}/> 回听
              </button>
              <button type="button" className="mini" onClick={() => onJump(sample.id)}>
                {format(sample.start_ms)}
              </button>
              <span className="speaker-sample-text" title={sample.zh || sample.ja}>
                {sample.zh || sample.ja}
              </span>
            </div>)}
          </div>
        </div>)}
      </div>
      <datalist id="cluster-existing-speakers">
        {existingSpeakers.map((name) => <option key={name} value={name}/>)}
      </datalist>
      <div className="speaker-cluster-footer">
        <div className="speaker-cluster-opts">
          <label><input type="checkbox" checked={!overwriteExisting}
            onChange={(e) => setOverwriteExisting(!e.target.checked)}/> 仅填充空白角色</label>
          <label><input type="checkbox" checked={skipLowConfidence}
            onChange={(e) => setSkipLowConfidence(e.target.checked)}/> 跳过低置信短句</label>
        </div>
        <button type="button" className="primary" disabled={!hasMapping} onClick={apply}>
          批量映射角色
        </button>
      </div>
    </> : !running && <p className="episode-editor-note">点击「生成候选分组」，约 1–2 秒即可按声学特征自动分出候选说话人。</p>}
  </section>
}
