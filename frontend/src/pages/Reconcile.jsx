import React, { useEffect, useState } from 'react'
import { api } from '../api'

const REJECT_LABELS = {
  FROZEN_AFTER_ADMIT: '入闸后翻红已冻结',
  PIN_GAP_UNPINNED_RED: '翻红已现但冻结钉未立',
  PIN_GAP_ADMIT_SNAPSHOT_RED: '入闸快照为红，冻结钉未立',
}

export default function Reconcile() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const load = () => api('/对账').then(setData).catch((e) => setErr(e.message))
  useEffect(() => { load() }, [])
  if (err) return <div className="panel err">{err}</div>
  if (!data) return <div className="panel">加载中</div>
  const s = data.发版统计 || {}
  const bucket = data.推进桶 || {}
  return (
    <div className="panel">
      <h2>发布对账</h2>
      <div className="grid">
        {Object.entries(s).map(([k, v]) => (
          <div className="stat" key={k}><div className="n">{v}</div><div className="l">{k}</div></div>
        ))}
        <div className="stat"><div className="n">{data.晋升事件数}</div><div className="l">晋升事件数</div></div>
        <div className="stat stat-frozen"><div className="n">{data.冻结数 ?? 0}</div><div className="l">冻结数</div></div>
        <div className={`stat ${data.冻结钉缺口数 ? 'stat-reject' : ''}`}>
          <div className="n">{data.冻结钉缺口数 ?? 0}</div><div className="l">冻结钉缺口</div>
        </div>
        <div className="stat stat-reject"><div className="n">{data.晋升拒绝数 ?? 0}</div><div className="l">晋升拒绝数</div></div>
      </div>

      <h2>推进桶 · 推进差额（与审计时序同刷）</h2>
      <div className={`bucket ${data.无缺口 ? 'bucket-ok' : 'bucket-gap'}`}>
        <span>放行晋升 {bucket.放行晋升数 ?? '—'}</span>
        <span>计入推进 {bucket.计入推进数 ?? '—'}</span>
        <span>推进差额 <b>{data.推进差额 ?? '—'}</b></span>
        <span className={bucket.翻红后放行数 ? 'err' : ''}>翻红后放行 {bucket.翻红后放行数 ?? '—'}</span>
        <span className={bucket.钉缺口单数 ? 'err' : ''}>钉缺口单 {bucket.钉缺口单数 ?? '—'}</span>
        <span><b>{data.无缺口 ? '无缺口' : '有缺口'}</b></span>
      </div>

      <h2>冻结清单（钉 · 拒因码同屏对读）</h2>
      <div className="table-wrap">
        <table>
          <thead><tr><th>发版单号</th><th>应用</th><th>状态</th><th>流水线</th><th>入闸快照</th><th>入闸后翻红时间</th><th>冻结钉</th><th>拒因码</th></tr></thead>
          <tbody>
            {(data.冻结清单 || []).map((r) => (
              <tr key={r.编号} className="row-frozen">
                <td>{r.发版单号}</td><td>{r.应用}</td><td>{r.状态}</td>
                <td><span className={`lamp lamp-${r.流水线}`}>{r.流水线}</span></td>
                <td>{r.入闸流水线快照 || '-'}</td><td>{r.入闸后翻红时间 || '-'}</td>
                <td><span className="tag tag-frozen">{r.冻结钉 || '已立'}</span></td>
                <td>{r.拒因码 || '-'}</td>
              </tr>
            ))}
            {(!data.冻结清单 || data.冻结清单.length === 0) && (
              <tr><td colSpan="8" className="muted">无冻结单</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <h2>冻结钉缺口清单（缺口未清即不得计入推进成功）</h2>
      <div className="table-wrap">
        <table>
          <thead><tr><th>发版单号</th><th>应用</th><th>状态</th><th>流水线</th><th>入闸快照</th><th>冻结钉</th><th>缺口落点</th><th>拒因码</th></tr></thead>
          <tbody>
            {(data.冻结钉缺口清单 || []).map((r) => (
              <tr key={r.编号} className="row-frozen">
                <td>{r.发版单号}</td><td>{r.应用}</td><td>{r.状态}</td>
                <td><span className={`lamp lamp-${r.流水线}`}>{r.流水线}</span></td>
                <td>{r.入闸流水线快照 || '-'}</td>
                <td><span className="tag tag-gap">{r.冻结钉}</span></td>
                <td>{r.冻结钉落点 || '-'}</td>
                <td>{r.拒因码 || '-'}</td>
              </tr>
            ))}
            {(!data.冻结钉缺口清单 || data.冻结钉缺口清单.length === 0) && (
              <tr><td colSpan="8" className="muted">无缺口</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <h2>晋升拒绝清单（拒因码可核）</h2>
      <div className="table-wrap">
        <table>
          <thead><tr><th>发版单号</th><th>目标环境</th><th>时间</th><th>拒因码</th><th>释义</th><th>拒因</th></tr></thead>
          <tbody>
            {(data.晋升拒绝清单 || []).map((r) => (
              <tr key={r.编号}>
                <td>{r.发版单号}</td><td>{r.目标环境 || '-'}</td><td>{r.时间}</td>
                <td>{r.拒因码 || '-'}</td>
                <td>{r.拒因码释义 || REJECT_LABELS[r.拒因码] || '-'}</td>
                <td>{r.拒因}</td>
              </tr>
            ))}
            {(!data.晋升拒绝清单 || data.晋升拒绝清单.length === 0) && (
              <tr><td colSpan="6" className="muted">无晋升拒绝</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <h2>名册与实例</h2>
      <div className="table-wrap">
        <table>
          <thead><tr><th>应用</th><th>环境</th><th>名册版本</th><th>实例版本们</th><th>红灯数</th></tr></thead>
          <tbody>
            {(data.名册与实例 || []).map((r, i) => (
              <tr key={i}><td>{r.应用}</td><td>{r.环境}</td><td>{r.名册版本}</td><td>{r.实例版本们 || '-'}</td><td>{r.红灯数}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row"><button type="button" className="secondary" onClick={load}>刷新</button></div>
    </div>
  )
}
