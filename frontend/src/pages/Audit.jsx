import React, { useEffect, useState } from 'react'
import { api } from '../api'

export default function Audit() {
  const [rows, setRows] = useState([])
  const [side, setSide] = useState(null)
  const [err, setErr] = useState('')
  const load = async () => {
    try {
      setRows(await api('/审计'))
      setSide(await api('/审计/旁读').catch(() => null))
    } catch (e) { setErr(e.message) }
  }
  useEffect(() => { load() }, [])
  const bucket = (side && side.推进桶) || {}
  return (
    <div className="panel">
      <h2>审计流水</h2>
      {err && <p className="err">{err}</p>}

      {side && (
        <>
          <h2>审计时序旁读 · 推进桶</h2>
          <div className={`bucket ${side.无缺口 ? 'bucket-ok' : 'bucket-gap'}`}>
            <span>放行晋升 {bucket.放行晋升数 ?? '—'}</span>
            <span>计入推进 {bucket.计入推进数 ?? '—'}</span>
            <span>推进差额 <b>{bucket.推进差额 ?? '—'}</b></span>
            <span className={bucket.翻红后放行数 ? 'err' : ''}>翻红后放行 {bucket.翻红后放行数 ?? '—'}</span>
            <span className={bucket.钉缺口单数 ? 'err' : ''}>钉缺口单 {bucket.钉缺口单数 ?? '—'}</span>
            <span><b>{side.无缺口 ? '无缺口' : '有缺口'}</b></span>
          </div>
          {(side.翻红后放行事件 || []).length > 0 && (
            <>
              <h2 className="err">假推进回执揭穿（翻红后的放行事件）</h2>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>发版单号</th><th>冻结</th><th>入闸后翻红时间</th><th>放行时间</th><th>备注</th></tr></thead>
                  <tbody>
                    {side.翻红后放行事件.map((e) => (
                      <tr key={e.事件编号} className="row-frozen">
                        <td>{e.发版单号}</td><td>{e.冻结 ? '是' : '否'}</td>
                        <td>{e.入闸后翻红时间 || '-'}</td><td>{e.放行时间}</td><td>{e.备注}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}

      <h2>审计流水</h2>
      <div className="table-wrap">
        <table>
          <thead><tr><th>时间</th><th>类别</th><th>动作</th><th>关联</th><th>拒因码</th><th>备注</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.编号}>
                <td>{r.时间}</td><td>{r.类别}</td><td>{r.动作}</td><td>{r.关联编号 || '-'}</td>
                <td>{r.拒因码 || '-'}</td><td>{r.备注}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row"><button type="button" className="secondary" onClick={load}>刷新</button></div>
    </div>
  )
}
