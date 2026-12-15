import { useEffect, useState } from 'react';
import { api, apiErrorMessage, get, post } from '../services/api';
import { useConnections } from '../context/ConnectionContext';

const blank = { connection_name: '', consumer_number: '', account_number: '', contract_number: '', identifier_type: 'Reference Number', identifier_value: '' };
const mask = (value) => value ? `${'•'.repeat(Math.max(0, value.length - 4))}${value.slice(-4)}` : 'Not provided';
const identifierTypes = [
  ['Reference Number', 'Reference ID'],
  ['Customer ID', 'Customer ID'],
  ['Meter Number', 'Meter ID'],
  ['Service Number', 'Service ID'],
  ['Premise Number', 'Premise ID'],
  ['Other', 'Other'],
];
const identifierLabel = (type) => ({
  'Consumer Number': 'Bill ID',
  'Reference Number': 'Reference ID',
  'Account Number': 'Account ID',
  'Contract Number': 'Contract ID',
  'Customer ID': 'Customer ID',
  'Meter Number': 'Meter ID',
  'Service Number': 'Service ID',
  'Premise Number': 'Premise ID',
}[type] || 'Bill ID');

export default function ConnectionsPage() {
  const { connections, selectedId, setSelectedId, refresh, loading: connectionsLoading, error: connectionError } = useConnections();
  const [form, setForm] = useState(blank);
  const [editing, setEditing] = useState('');
  const [message, setMessage] = useState('');
  const [unassigned, setUnassigned] = useState([]);
  const [unassignedError, setUnassignedError] = useState('');
  const [unassignedLoading, setUnassignedLoading] = useState(true);
  const [assignTo, setAssignTo] = useState({});
  const [details, setDetails] = useState(null);

  const loadUnassigned = async () => {
    setUnassignedLoading(true);
    try {
      setUnassigned(await get('/connections/unassigned-bills'));
      setUnassignedError('');
      return true;
    } catch (error) {
      const errorMessage = apiErrorMessage(error, 'Could not load unassigned bills.');
      setUnassignedError(errorMessage);
      setMessage(errorMessage);
      return false;
    } finally {
      setUnassignedLoading(false);
    }
  };
  useEffect(() => { loadUnassigned(); }, []);

  async function save(event) {
    event.preventDefault();
    setMessage('');
    try {
      if (editing) {
        const updates = { ...form };
        delete updates.identifier_type;
        delete updates.identifier_value;
        if (!updates.consumer_number.trim()) delete updates.consumer_number;
        await api.patch(`/connections/${editing}`, updates);
      }
      else {
        const { identifier_type, identifier_value, ...connection } = form;
        await post('/connections', {
          ...connection,
          consumer_number: connection.consumer_number.trim() || null,
          account_number: connection.account_number.trim() || null,
          contract_number: connection.contract_number.trim() || null,
          identifiers: identifier_value.trim() ? [{ identifier_type, identifier_value }] : [],
        });
      }
      setForm(blank);
      setEditing('');
      await refresh();
      const loaded = await loadUnassigned();
      if (loaded) setMessage(editing ? 'Connection updated.' : 'Connection created.');
    } catch (error) { setMessage(apiErrorMessage(error, 'Could not save this connection.')); }
  }

  async function remove(connection) {
    if (!window.confirm(`Remove ${connection.connection_name}? Its saved bills will stay available without a connection.`)) return;
    try {
      await api.delete(`/connections/${connection.id}?confirm=true`);
      if (String(connection.id) === selectedId) setSelectedId('');
      setDetails(null);
      await refresh();
      const loaded = await loadUnassigned();
      if (loaded) setMessage('Connection removed. Its saved bills are still available without a connection.');
    } catch (error) { setMessage(apiErrorMessage(error, 'Could not delete this connection.')); }
  }

  async function showDetails(connection) {
    try { setDetails(await get(`/connections/${connection.id}`)); }
    catch (error) { setMessage(apiErrorMessage(error, 'Could not load connection details.')); }
  }

  async function assign(bill) {
    const connectionId = assignTo[bill.id];
    if (!connectionId) return;
    try {
      await post(`/bills/${bill.id}/connection`, { connection_id: Number(connectionId) });
      const loaded = await loadUnassigned();
      await refresh();
      if (details) setDetails(await get(`/connections/${details.id}`));
      if (loaded) setMessage(`Bill ${bill.billing_period} linked to the connection.`);
    } catch (error) { setMessage(apiErrorMessage(error, 'Could not assign this bill. Check for a duplicate month.')); }
  }

  return <>
    <div className="page-title"><div><div className="eyebrow">YOUR ELECTRICITY SUPPLIES</div><h1>Connections</h1><p>Each connection is one electricity supply, such as Home, Office, or Rental. Bills stay with the supply they belong to.</p></div></div>
    {message && <div className="notice" role="alert">{message}<button className="icon-btn" onClick={() => setMessage('')}>×</button></div>}
    <div className="two-col connections-layout">
      <section className="card"><div className="card-head"><div><h2>{editing ? 'Edit Electricity Supply' : 'Add Electricity Supply'}</h2><p>Name a supply and add any IDs shown on its bill.</p></div></div>
        <form onSubmit={save}>
          <div className="field-grid connection-fields">
            <label>Connection name<input required maxLength="100" placeholder="Home, Office, or Rental" value={form.connection_name} onChange={(e) => setForm({ ...form, connection_name: e.target.value })}/></label>
            <label>Main bill ID (optional)<input maxLength="120" placeholder="Use the name and number shown on your bill" value={form.consumer_number} onChange={(e) => setForm({ ...form, consumer_number: e.target.value })}/><small className="field-help">Providers use different names, such as consumer, reference, or meter ID.</small></label>
            <label>Account ID (optional)<input maxLength="120" value={form.account_number} onChange={(e) => setForm({ ...form, account_number: e.target.value })}/></label>
            <label>Contract ID (optional)<input maxLength="120" value={form.contract_number} onChange={(e) => setForm({ ...form, contract_number: e.target.value })}/></label>
            {!editing && <><label>Another ID type (optional)<select value={form.identifier_type} onChange={(e) => setForm({ ...form, identifier_type: e.target.value })}>{identifierTypes.map(([value,label]) => <option key={value} value={value}>{label}</option>)}</select></label><label>Another ID (optional)<input maxLength="120" value={form.identifier_value} onChange={(e) => setForm({ ...form, identifier_value: e.target.value })}/></label></>}
          </div>
          <button className="button primary">{editing ? 'Save changes' : 'Add connection'}</button>
          {editing && <button type="button" className="button secondary cancel-edit" onClick={() => { setEditing(''); setForm(blank); }}>Cancel</button>}
        </form>
      </section>
      <section className="card"><div className="card-head"><div><h2>Your Electricity Supplies</h2><p>Choose a supply to keep its bills and insights together.</p></div></div>
        {connectionsLoading ? <div className="loading-state" role="status">Loading electricity supplies...</div> : connectionError ? <div className="empty" role="status"><strong>Electricity supplies are unavailable</strong><small>Check the connection error above and try again.</small></div> : connections.length ? <div className="connection-list">{connections.map((connection) => <article className={`connection-card ${String(connection.id) === selectedId ? 'selected' : ''}`} key={connection.id}>
          <div className="connection-card-title"><div><b>{connection.connection_name}</b><small>{identifierLabel(connection.primary_identifier_type)} · {mask(connection.primary_identifier_value || connection.consumer_number)}</small></div><input aria-label={`Select ${connection.connection_name}`} type="radio" checked={String(connection.id) === selectedId} onChange={() => setSelectedId(connection.id)}/></div>
          <div className="connection-stats"><span>{connection.bill_count ?? 0} saved bills</span><span>Latest: {connection.latest_billing_month || '—'}</span>{connection.latest_bill_amount != null && <span>Rs {Number(connection.latest_bill_amount).toFixed(2)}</span>}</div>
          <div className="connection-identifiers"><small>Account ID · {mask(connection.account_number)}</small><small>Contract ID · {mask(connection.contract_number)}</small>{connection.identifiers?.filter((item) => !['Consumer Number','Account Number','Contract Number'].includes(item.identifier_type)).map((item) => <small key={`${item.identifier_type}-${item.identifier_value}`}>{identifierLabel(item.identifier_type)} · {mask(item.identifier_value)}</small>)}</div>
          <div className="connection-actions"><button className="link-button" onClick={() => showDetails(connection)}>View saved bills</button><button className="link-button" onClick={() => { setEditing(String(connection.id)); setForm({ ...blank, connection_name: connection.connection_name, consumer_number: connection.primary_identifier_type === 'Consumer Number' ? connection.consumer_number : '', account_number: connection.account_number || '', contract_number: connection.contract_number || '' }); }}>Edit</button><button className="link-button danger" onClick={() => remove(connection)}>Remove connection</button></div>
        </article>)}</div> : <div className="empty"><strong>No connections yet</strong><small>Add one to start keeping bills and predictions separate.</small></div>}
      </section>
    </div>
    {details && <section className="card"><div className="card-head"><div><h2>Saved bills for {details.connection_name}</h2><p>Bill ID {mask(details.primary_identifier_value || details.consumer_number)} · Account ID {mask(details.account_number)} · Contract ID {mask(details.contract_number)}</p></div><button className="link-button" onClick={() => setDetails(null)}>Close</button></div><div className="table-wrap"><table><thead><tr><th>Billing month</th><th>Usage</th><th>Amount</th><th>Move bill to</th><th></th></tr></thead><tbody>{details.bills.map((bill) => <tr key={bill.id}><td>{bill.billing_period}</td><td>{Number(bill.units_consumed_kwh).toFixed(2)} kWh</td><td>{bill.total_payable == null ? '—' : `Rs ${Number(bill.total_payable).toFixed(2)}`}</td><td><select aria-label={`Move bill ${bill.billing_period} to`} value={assignTo[bill.id] || ''} onChange={(e) => setAssignTo({ ...assignTo, [bill.id]: e.target.value })}><option value="">Choose a connection</option>{connections.filter((item) => item.id !== details.id).map((item) => <option key={item.id} value={item.id}>{item.connection_name}</option>)}</select></td><td><button className="button secondary" disabled={!assignTo[bill.id]} onClick={() => assign(bill)}>Move</button></td></tr>)}</tbody></table></div></section>}
    <section className="card"><div className="card-head"><div><h2>Bills without a connection</h2><p>Saved bills that are not linked to a supply yet.</p></div></div>
      {unassignedLoading ? <div className="loading-state" role="status">Loading bills without a connection...</div> : unassignedError ? <div className="empty" role="alert"><strong>Unassigned bills are unavailable</strong><small>{unassignedError}</small></div> : unassigned.length ? <div className="table-wrap"><table><thead><tr><th>Billing month</th><th>Usage</th><th>Connect to</th><th></th></tr></thead><tbody>{unassigned.map((bill) => <tr key={bill.id}><td>{bill.billing_period}</td><td>{Number(bill.units_consumed_kwh).toFixed(2)} kWh</td><td><select aria-label={`Connection for ${bill.billing_period}`} value={assignTo[bill.id] || ''} onChange={(e) => setAssignTo({ ...assignTo, [bill.id]: e.target.value })}><option value="">Choose a supply</option>{connections.map((item) => <option key={item.id} value={item.id}>{item.connection_name} · {mask(item.consumer_number)}</option>)}</select></td><td><button className="button secondary" disabled={!assignTo[bill.id]} onClick={() => assign(bill)}>Link bill</button></td></tr>)}</tbody></table></div> : <div className="empty"><strong>No bills need linking</strong></div>}
    </section>
  </>;
}
