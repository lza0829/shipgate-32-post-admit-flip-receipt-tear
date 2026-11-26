import React, { useEffect, useState } from 'react'
import { api } from '../api'

export default function Releases() {
  const [rows, setRows] = useState([])
  const [apps, setApps] = useState([])
  const [appId, setAppId] = useState('')
  const [ver, setVer] = useState('')
  const [digest, setDigest] = useState('')
  const [err, setErr] = useState('')
  const [detail, setDetail] = useState(null)
  const openDetail = async (id) => {
    try { setDetail(await api(`/发版单/${id}`)) } catch (e) { setErr(e.message) }
  }
  const load = async () => {
    setRows(await api('/发版单'))
    const a = await api('/应用')
    setApps(a)
    if (!appId && a[0]) setAppId(String(a[0].编号))
  }
  useEffect(() => { load().catch((e) => setErr(e.message)) }, [])
  const create = async () => {
    setErr('')
    try {
      await api('/发版单', {
        method: 'POST',
        body: JSON.stringify({ 应用编号: Number(appId), 目标版本: ver, 制品摘要: digest }),
      })
      setVer(''); setDigest(''); load()
    } catch (e) { setErr(e.message) }
  }
  const pipeline = async (id, status) => {
    setErr('')
    try {
      await api(`/发版单/${id}/流水线`, { method: 'POST', body: JSON.stringify({ 流水线: status }) })
      load()
    } catch (e) { setErr(e.message) }
  }
  const admit = async (id) => {
    setErr('')
    try {
      await api(`/发版单/${id}/入闸`, { method: 'POST', body: '{}' })
      load()
    } catch (e) { setErr(e.message) }
  }
  return (
    <div className="panel">
      <h2>发版单</h2>
      {err && <p className="err">{err}</p>}
      <div className="row">
        <label>应用
          <select value={appId} onChange={(e) => setAppId(e.target.value)}>
            {apps.map((a) => <option key={a.编号} value={a.编号}>{a.名称}</option>)}
          </select>
        </label>
        <label>目标版本<input value={ver} onChange={(e) => setVer(e.target.value)} placeholder="1.4.0" /></label>
        <label>制品摘要<input value={digest} onChange={(e) => setDigest(e.target.value)} placeholder="sha256:..." /></label>
        <button type="button" onClick={create}>申请入闸</button>
        <button type="button" className="secondary" onClick={() => load().catch((e) => setErr(e.message))}>刷新</button>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>发版单号</th><th>应用</th><th>目标版本</th><th>状态</th><th>流水线</th><th>入闸快照</th><th>冻结钉</th><th>拒因码</th><th>入闸后翻红时间</th><th>当前环境</th><th>操作</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.编号} className={r.冻结钉 === '已立' || r.冻结钉 === '缺口' ? 'row-frozen' : ''}>
                <td>{r.发版单号}</td><td>{r.应用}</td><td>{r.目标版本}</td>
                <td>{r.状态}</td>
                <td><span className={`lamp lamp-${r.流水线}`}>{r.流水线}</span></td>
                <td><span className={`lamp lamp-${r.入闸流水线快照 || '未回执'}`}>{r.入闸流水线快照 || '未回执'}</span></td>
                <td>{r.冻结钉 === '已立'
                  ? <span className="tag tag-frozen">已立</span>
                  : r.冻结钉 === '缺口'
                    ? <span className="tag tag-gap">缺口</span>
                    : '—'}</td>
                <td>{r.拒因码 || '—'}</td>
                <td>{r.入闸后翻红时间 || '-'}</td>
                <td>{r.当前环境 || '-'}</td>
                <td>
                  <button type="button" className="secondary" onClick={() => pipeline(r.编号, '绿')}>流水线绿</button>{' '}
                  <button type="button" className="danger" onClick={() => pipeline(r.编号, '红')}>流水线红</button>{' '}
                  <button type="button" onClick={() => admit(r.编号)}>入闸</button>{' '}
                  <button type="button" className="secondary" onClick={() => openDetail(r.编号)}>发版详情</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {detail && (
        <div className="detail">
          <h2>发版详情 · 推进旁读</h2>
          <div className={`bucket ${detail.冻结拦截 ? 'bucket-gap' : 'bucket-ok'}`}>
            <span>快照 {detail.入闸流水线快照 || '未回执'}</span>
            <span>冻结钉 {detail.冻结钉}{detail.冻结钉落点 ? `（${detail.冻结钉落点}）` : ''}</span>
            <span className={detail.冻结拦截 ? 'err' : ''}>拒因码 {detail.拒因码 || '—'}</span>
            <span className={detail.推进差额 ? 'err' : ''}>推进差额 {detail.推进差额 ?? '—'}</span>
            <span>推进成功 {detail.推进成功 ? '是' : '否'}</span>
          </div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>时间</th><th>从→到</th><th>裁决</th><th>拒因码</th><th>备注</th></tr></thead>
              <tbody>
                {(detail.晋升事件 || []).map((e) => (
                  <tr key={e.编号}><td>{e.时间}</td><td>{e.从环境 || '—'}→{e.到环境}</td>
                    <td>{e.裁决}</td><td>{e.拒因码 || '—'}</td><td>{e.备注}</td></tr>
                ))}
                {(detail.晋升事件 || []).length === 0 && (
                  <tr><td colSpan="5" className="muted">无晋升事件</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
