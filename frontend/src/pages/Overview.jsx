import React, { useEffect, useState } from 'react'
import { api } from '../api'

export default function Overview() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const load = () => api('/总览').then(setData).catch((e) => setErr(e.message))
  useEffect(() => { load() }, [])
  if (err) return <div className="panel err">{err}</div>
  if (!data) return <div className="panel">加载中</div>
  const d = data.分布 || {}
  const bucket = data.推进桶 || {}
  return (
    <div className="panel">
      <h2>总览</h2>
      <div className="grid">
        {Object.entries(d).map(([k, v]) => (
          <div className="stat" key={k}><div className="n">{v}</div><div className="l">{k}</div></div>
        ))}
        <div className="stat stat-frozen"><div className="n">{data.冻结数 ?? 0}</div><div className="l">冻结（入闸后翻红）</div></div>
        <div className={`stat ${data.冻结钉缺口数 ? 'stat-reject' : ''}`}>
          <div className="n">{data.冻结钉缺口数 ?? 0}</div><div className="l">冻结钉缺口</div>
        </div>
      </div>
      <div className={`bucket ${data.无缺口 ? 'bucket-ok' : 'bucket-gap'}`}>
        <span>推进桶 · 放行 {bucket.放行晋升数 ?? '—'}</span>
        <span>计入推进 {bucket.计入推进数 ?? '—'}</span>
        <span className={bucket.翻红后放行数 ? 'err' : ''}>翻红后放行 {bucket.翻红后放行数 ?? '—'}</span>
        <span className={bucket.钉缺口单数 ? 'err' : ''}>钉缺口单 {bucket.钉缺口单数 ?? '—'}</span>
        <span><b>{data.无缺口 ? '无缺口' : '有缺口'}</b></span>
      </div>
      <h2>在途发版</h2>
      <div className="table-wrap">
        <table>
          <thead><tr><th>发版单号</th><th>应用</th><th>目标版本</th><th>状态</th><th>当前环境</th><th>流水线</th><th>入闸快照</th><th>冻结钉</th><th>拒因码</th><th>入闸后翻红时间</th></tr></thead>
          <tbody>
            {(data.在途 || []).map((r) => (
              <tr key={r.编号} className={r.冻结钉 === '已立' || r.冻结钉 === '缺口' ? 'row-frozen' : ''}>
                <td>{r.发版单号}</td><td>{r.应用}</td><td>{r.目标版本}</td><td>{r.状态}</td>
                <td>{r.当前环境 || '-'}</td>
                <td><span className={`lamp lamp-${r.流水线}`}>{r.流水线}</span></td>
                <td><span className={`lamp lamp-${r.入闸流水线快照 || '未回执'}`}>{r.入闸流水线快照 || '未回执'}</span></td>
                <td>{r.冻结钉 === '已立'
                  ? <span className="tag tag-frozen">已立</span>
                  : r.冻结钉 === '缺口'
                    ? <span className="tag tag-gap">缺口</span>
                    : '—'}</td>
                <td>{r.拒因码 || '—'}</td>
                <td>{r.入闸后翻红时间 || '-'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h2>各环境版本</h2>
      <div className="table-wrap">
        <table>
          <thead><tr><th>应用</th><th>环境</th><th>版本</th><th>更新时间</th></tr></thead>
          <tbody>
            {(data.环境版本 || []).map((v, i) => (
              <tr key={i}><td>{v.应用}</td><td>{v.环境}</td><td>{v.版本}</td><td>{v.更新时间}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row"><button type="button" className="secondary" onClick={load}>刷新</button></div>
    </div>
  )
}
