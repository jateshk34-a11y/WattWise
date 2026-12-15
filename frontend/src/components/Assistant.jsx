import { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { api, apiErrorMessage, get, post } from '../services/api';
import { useConnections } from '../context/ConnectionContext';

const THREAD_STORAGE_KEY = 'wattwise.assistantThreadId';
function createThreadId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (character) => {
    const random = Math.floor(Math.random() * 16);
    return (character === 'x' ? random : (random & 0x3) | 0x8).toString(16);
  });
}
function readThreadId() {
  try {
    const saved = globalThis.sessionStorage?.getItem(THREAD_STORAGE_KEY);
    if (saved) return saved;
    const created = createThreadId();
    globalThis.sessionStorage?.setItem(THREAD_STORAGE_KEY, created);
    return created;
  } catch { return createThreadId(); }
}

const markdownComponents = {
  table: ({ node, ...props }) => <div className="assistant-table-wrap"><table {...props} /></div>,
};

function renderableMarkdown(content) {
  // Keep raw HTML disabled in ReactMarkdown while making model line breaks readable.
  return String(content || '').replace(/<br\s*\/?\s*>/gi, ' / ');
}

export default function Assistant() {
  const { selectedId } = useConnections();
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState([]);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [failureRouting, setFailureRouting] = useState(null);
  const [historyConsent, setHistoryConsent] = useState(false);
  const [billConsent, setBillConsent] = useState(false);
  const [threadId, setThreadId] = useState(readThreadId);
  const chatLogRef = useRef(null);

  useEffect(() => {
    if (open && chatLogRef.current) {
      chatLogRef.current.scrollTop = chatLogRef.current.scrollHeight;
    }
  }, [open, messages, busy, error]);

  async function send(event) {
    event.preventDefault();
    if (!text.trim() || busy) return;
    const question = text.trim();
    const prior = messages;
    setMessages([...prior, { role: 'user', content: question }]);
    setText('');
    setBusy(true);
    setError('');
    setFailureRouting(null);
    try {
      let confirmed_bill = null;
      if (billConsent) {
        const saved = await get('/bills', selectedId ? { params: { connection_id: Number(selectedId) } } : undefined);
        const bill = saved.at(-1);
        if (bill) {
          confirmed_bill = Object.fromEntries(
            ['provider', 'billing_period', 'units_consumed_kwh', 'electricity_charges', 'fixed_charges', 'taxes', 'adjustments', 'total_payable'].map((key) => [
              key === 'billing_period' ? 'billing_month' : key,
              {
                value: bill[key] ?? null,
                verification_status: bill[key] == null ? 'user_confirmed_unavailable' : 'user_confirmed',
              },
            ]),
          );
        }
      }
      const response = await post('/assistant/chat', {
        question,
        thread_id: threadId,
        conversation_history: prior.slice(-20),
        historical_context_consent: historyConsent,
        confirmed_bill_consent: billConsent,
        confirmed_bill,
        connection_id: selectedId ? Number(selectedId) : null,
      });
      setMessages((current) => [...current, {
        role: 'assistant',
        content: response.answer,
        routing: {
          selected_agent: response.selected_agent,
          executed_tools: response.executed_tools,
          workflow_status: response.workflow_status,
        },
      }]);
    } catch (requestError) {
      const detail = requestError?.response?.data?.detail;
      if (detail && typeof detail === 'object') setFailureRouting(detail);
      setError(typeof detail?.message === 'string'
        ? detail.message
        : apiErrorMessage(requestError, 'The assistant could not respond. Check that the API is running and configured.'));
    } finally {
      setBusy(false);
    }
  }

  async function clearConversation() {
    try {
      await api.delete(`/assistant/threads/${threadId}`);
      setMessages([]);
      const nextThread = createThreadId();
      setThreadId(nextThread);
      try { globalThis.sessionStorage?.setItem(THREAD_STORAGE_KEY, nextThread); } catch { /* Storage may be unavailable. */ }
      setError('');
    } catch {
      setError('Could not clear saved assistant memory. Try again when the API is available.');
    }
  }

  return (
    <>
      <button className="assistant-fab" aria-label="Open WattWise assistant" onClick={() => setOpen(true)}>
        {'\u2726'} <span>Ask WattWise</span>
      </button>
      {open && (
        <aside className="chat-panel">
          <header>
            <div><small>WATTWISE ASSISTANT</small><h3>How can I help?</h3></div>
            <button className="icon-btn" onClick={() => setOpen(false)} aria-label="Close chat">{'\u00d7'}</button>
          </header>
          <div className="chat-log" ref={chatLogRef}>
            {messages.length === 0 && <p className="muted">Ask about electricity bills, units, or energy terms. No request is made until you send a message.</p>}
            {messages.map((message, index) => <div className={'bubble ' + message.role} key={index}>
              {message.role === 'assistant' && message.routing?.selected_agent && <small className="assistant-routing" aria-label="Assistant routing">
                Supervisor / {message.routing.selected_agent === 'bill_analysis' ? 'Bill Analysis Agent' : 'Energy Insights Agent'}
                <br />Tools: {message.routing.executed_tools.length ? message.routing.executed_tools.join(', ') : 'none'} / {message.routing.workflow_status}
              </small>}
              {message.role === 'assistant'
                ? <div className="assistant-markdown"><ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{renderableMarkdown(message.content)}</ReactMarkdown></div>
                : message.content}
            </div>)}
            {busy && <div className="bubble assistant">Thinking...</div>}
            {error && <><p className="error">{error}</p>{failureRouting?.workflow_status && <small className="assistant-routing" aria-label="Assistant routing">
              {failureRouting.selected_agent ? `Supervisor / ${failureRouting.selected_agent === 'bill_analysis' ? 'Bill Analysis Agent' : 'Energy Insights Agent'}` : 'Supervisor could not select an agent'}
              <br />Tools: {failureRouting.executed_tools?.length ? failureRouting.executed_tools.join(', ') : 'none'} / {failureRouting.workflow_status}
            </small>}</>}
          </div>
          <label className="consent"><input type="checkbox" checked={billConsent} disabled={!selectedId} onChange={(event) => setBillConsent(event.target.checked)} /> Include latest saved bill details</label>
          <label className="consent"><input type="checkbox" checked={historyConsent} disabled={!selectedId} onChange={(event) => setHistoryConsent(event.target.checked)} /> Include a sanitized summary of saved history</label>
          <form onSubmit={send} className="chat-form">
            <textarea value={text} onChange={(event) => setText(event.target.value)} placeholder="Write a message..." rows="2" />
            <button className="button primary" disabled={busy || !text.trim()}>Send</button>
          </form>
          <button className="link-button" onClick={clearConversation}>Clear conversation</button>
        </aside>
      )}
    </>
  );
}
