import React, { useEffect, useState } from 'react'
import { api } from '../api'

// 晋升入口读数顺序（事故收口）：先读翻红旁读与冻结钉 → 再核快照旁读与晋升事件
// → 推进桶末段对齐推进差额与审计时序。任何一步出现冻结钉/缺口，按钮都必须关闸。
const REJECT_LABELS = {
  FROZEN_AFTER_ADMIT: '入闸后翻红已冻结',
  PIN_GAP_UNPINNED_RED: '翻红已现但冻结钉未立',
  PIN_GAP_ADMIT_SNAPSHOT_RED: '入闸快照为红，冻结钉未立',
}

export default function Promote() {
  const [rows, setRows] = useState([])
  const [rid, setRid] = useState('')
  const [env, setEnv] = useState('预')
  const [err, setErr] = useState('')
  const [detail, setDetail] = useState(null)
  const [bucket, setBucket] = useState(null)

  const load = async () => {
    const all = await api('/发版单')
    const active = all.filter((r) => ['已入闸', '晋升中'].includes(r.状态))
    setRows(active)
    if (!rid && active[0]) setRid(String(active[0].编号))
    try {
      const overview = await api('/总览')
      setBucket(overview.推进桶 || null)
    } catch { setBucket(null) }
  }

  const loadDetail = async (id) => {
    if (!id) { setDetail(null); return }
    try {
      setDetail(await api(`/发版单/${id}`))
    } catch { setDetail(null) }
  }

  useEffect(() => { load().catch((e) => setErr(e.message)) }, [])
  useEffect(() => { loadDetail(rid) }, [rid])

  const selected = detail || rows.find((r) => String(r.编号) === String(rid)) || null
  // 冻结钉先读：钉成立或缺口未清时，晋升入口直接关闸（不是只改文案）
  const pin = selected ? (selected.冻结钉旁读 || {}) : null
  const blocked = !!selected && (
    !!pin?.blocked
    || selected.冻结钉 === '缺口'
    || selected.冻结钉 === '已立'
    || selected.冻结 === 1
  )
  const reasonCode = selected ? (selected.拒因码 || '') : ''

  const go = async () => {
    setErr('')
    if (blocked) {
      setErr(`晋升已关闸：${REJECT_LABELS[reasonCode] || reasonCode || '冻结钉/缺口未清'}，不得推进`)
      return
    }
    try {
      await api(`/发版单/${rid}/晋升`, { method: 'POST', body: JSON.stringify({ 目标环境: env }) })
      await load(); await loadDetail(rid)
    } catch (e) {
      setErr(e.message)
      await loadDetail(rid)
    }
  }

  const events = (detail && detail.晋升事件) || []
  const diff = detail ? detail.推进差额 : null

  return (
    <div className="panel">
      <h2>环境晋升</h2>
      {err && <p className="err">{err}</p>}
      <div className="row">
        <label>发版单
          <select value={rid} onChange={(e) => setRid(e.target.value)}>
            {rows.map((r) => <option key={r.编号} value={r.编号}>{r.发版单号} · {r.应用} · {r.当前环境}</option>)}
          </select>
        </label>
        <label>目标环境
          <select value={env} onChange={(e) => setEnv(e.target.value)}>
            <option value="测">测</option>
            <option value="预">预</option>
            <option value="产">产</option>
          </select>
        </label>
        <button type="button" onClick={go} disabled={blocked} title={blocked ? '冻结钉/缺口未清，禁止推进' : ''}>
          晋升
        </button>
        <button type="button" className="secondary" onClick={() => { load().catch((e) => setErr(e.message)); loadDetail(rid) }}>刷新</button>
      </div>

      {selected && (
        <div className="readout">
          {/* 1. 翻红旁读 + 冻结钉（先读） */}
          <div className={`readout-cell ${blocked ? 'readout-blocked' : ''}`}>
            <div className="readout-label">翻红旁读 · 冻结钉</div>
            <div className="readout-value">
              流水线 <span className={`lamp lamp-${selected.流水线}`}>{selected.流水线}</span>
              {' '}· 快照 <span className={`lamp lamp-${selected.入闸流水线快照 || '未回执'}`}>{selected.入闸流水线快照 || '未回执'}</span>
            </div>
            <div className="readout-value">
              冻结钉：{selected.冻结钉}
              {selected.冻结钉落点 ? `（${selected.冻结钉落点}）` : ''}
              {' '}· 拒因码：{selected.拒因码 || '—'}
              {selected.拒因码释义 ? `（${selected.拒因码释义}）` : ''}
            </div>
            {selected.入闸后翻红时间 && (
              <div className="muted">入闸后翻红：{selected.入闸后翻红时间}</div>
            )}
          </div>

          {/* 2. 快照旁读 + 晋升事件 */}
          <div className="readout-cell">
            <div className="readout-label">快照旁读 · 晋升事件</div>
            {events.length === 0 && <div className="muted">无晋升事件</div>}
            {events.map((e) => (
              <div key={e.编号} className="readout-value">
                {e.时间} · {e.从环境 || '—'}→{e.到环境} · {e.裁决}
                {e.拒因码 ? ` · ${e.拒因码}` : ''}
              </div>
            ))}
          </div>

          {/* 3. 推进桶末段：推进差额 + 审计时序 */}
          <div className="readout-cell">
            <div className="readout-label">推进桶 · 推进差额</div>
            <div className="readout-value">
              推进差额：<b className={diff ? 'err' : ''}>{diff ?? '—'}</b>
              {' '}· 推进成功：{detail && detail.推进成功 ? '是' : '否'}
            </div>
            {bucket && (
              <div className="readout-value">
                桶内放行 {bucket.放行晋升数} · 翻红后放行 {bucket.翻红后放行数} · 钉缺口 {bucket.钉缺口单数}
                {' '}· <b className={bucket.无缺口 ? '' : 'err'}>{bucket.无缺口 ? '无缺口' : '有缺口'}</b>
              </div>
            )}
          </div>
        </div>
      )}

      <div className="table-wrap">
        <table>
          <thead><tr><th>发版单号</th><th>应用</th><th>目标版本</th><th>状态</th><th>当前环境</th><th>流水线</th><th>入闸快照</th><th>冻结钉</th><th>拒因码</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.编号} className={r.冻结钉 === '已立' || r.冻结钉 === '缺口' ? 'row-frozen' : ''}>
                <td>{r.发版单号}</td><td>{r.应用}</td><td>{r.目标版本}</td><td>{r.状态}</td>
                <td>{r.当前环境}</td>
                <td><span className={`lamp lamp-${r.流水线}`}>{r.流水线}</span></td>
                <td><span className={`lamp lamp-${r.入闸流水线快照 || '未回执'}`}>{r.入闸流水线快照 || '未回执'}</span></td>
                <td>{r.冻结钉 === '已立'
                  ? <span className="tag tag-frozen">已立·禁止推进</span>
                  : r.冻结钉 === '缺口'
                    ? <span className="tag tag-gap">缺口</span>
                    : '—'}</td>
                <td>{r.拒因码 || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted">臂一「翻红即冻结」：入闸后流水线翻红的发版单整笔拒绝晋升；翻红已现而冻结钉未立即为缺口，缺口未清同样关闸。拒绝原因以拒因码写入晋升事件与审计，可重放核对。</p>
    </div>
  )
}
