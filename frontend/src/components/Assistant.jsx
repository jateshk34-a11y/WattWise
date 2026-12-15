import { useState } from 'react';
import { apiErrorMessage, post } from '../services/api';
import { useConnections } from '../context/ConnectionContext';

export default function Assistant() {
  const { selectedId } = useConnections();
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState([]);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [historyConsent, setHistoryConsent] = useState(false);
  const [billConsent, setBillConsent] = useState(false);

  async function send(event) {
    event.preventDefault();
    if (!text.trim() || busy) return;
    const question = text.trim();
    const prior = messages;
    setMessages([...prior, { role: 'user', content: question }]);
    setText('');
    setBusy(true);
    setError('');
    try {
      const response = await post('/assistant/chat', {
        question,
        conversation_history: prior.slice(-20),
        historical_context_consent: historyConsent,
        confirmed_bill_consent: billConsent,
        connection_id: selectedId ? Number(selectedId) : null,
      });
      setMessages((current) => [...current, { role: 'assistant', content: response.answer }]);
    } catch (requestError) {
      setError(apiErrorMessage(requestError, 'The assistant could not respond. Check that the API is running and configured.'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button className="assistant-fab" aria-label="Open WattWise assistant" onClick={() => setOpen(true)}>
        {'\u2726'} <span>Ask WattWise</span>
      </button>
      {open && (
        <aside className="chat-panel" role="dialog" aria-modal="false" aria-label="Ask WattWise assistant">
          <header>
            <div><small>WATTWISE ASSISTANT</small><h3>How can I help?</h3></div>
            <button className="icon-btn" onClick={() => setOpen(false)} aria-label="Close chat">{'\u00d7'}</button>
          </header>
          <div className="chat-log" aria-live="polite" aria-busy={busy}>
            {messages.length === 0 && <p className="muted">Ask about electricity bills, units, or energy terms in English or Roman Urdu. Apne bill ya bijli ke istemal ke bare mein poochhein. No request is made until you send a message.</p>}
            {messages.map((message, index) => <div className={'bubble ' + message.role} key={index}>{message.content}</div>)}
            {busy && <div className="bubble assistant">Thinking...</div>}
            {error && <p className="error" role="alert">{error}</p>}
          </div>
          <label className="consent"><input type="checkbox" checked={billConsent} disabled={!selectedId} onChange={(event) => setBillConsent(event.target.checked)} /> Include latest saved bill details</label>
          <label className="consent"><input type="checkbox" checked={historyConsent} disabled={!selectedId} onChange={(event) => setHistoryConsent(event.target.checked)} /> Include a sanitized summary of saved history</label>
          <form onSubmit={send} className="chat-form">
            <textarea aria-label="Message to Ask WattWise" value={text} onChange={(event) => setText(event.target.value)} placeholder="Write in English or Roman Urdu..." rows="2" />
            <button className="button primary" disabled={busy || !text.trim()}>Send</button>
          </form>
          <button className="link-button" onClick={() => setMessages([])}>Clear conversation</button>
        </aside>
      )}
    </>
  );
}
