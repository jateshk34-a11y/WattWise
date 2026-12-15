import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from './App.jsx';
import { get, post } from './services/api';
vi.mock('./services/api', () => ({ get: vi.fn(async path => path === '/dashboard' ? {total_saved_bills:0,latest_bill:null,monthly_summary:[],monthly_trend_data:[],recent_bills:[]} : []), post: vi.fn(async () => ({})), api: {patch: vi.fn(async () => ({})), delete: vi.fn(async () => ({})), defaults:{baseURL:'http://localhost'}}, apiErrorMessage: (error, fallback) => typeof error?.response?.data?.detail === 'string' ? error.response.data.detail : error?.response?.data?.detail?.map?.(item => item.msg).join('; ') || fallback }));
describe('WattWise navigation', () => {
  beforeEach(() => {
    vi.mocked(get).mockReset().mockImplementation(async (path) => path === '/dashboard' ? {total_saved_bills:0,latest_bill:null,monthly_summary:[],monthly_trend_data:[],recent_bills:[]} : []);
    vi.mocked(post).mockReset().mockResolvedValue({});
  });
  it('renders the dashboard and primary navigation', async () => {
    render(<MemoryRouter><App /></MemoryRouter>);
    expect(await screen.findByRole('heading', {name:'Dashboard'})).toBeTruthy();
    expect(screen.getByRole('link', {name:/Bill Management/})).toBeTruthy();
    expect(screen.getByRole('button', {name:/Open WattWise assistant/})).toBeTruthy();
  });

  it('maps the OCR fields into editable confirmation inputs and saves only confirmed fields', async () => {
    vi.mocked(get).mockImplementation(async (path) => {
      if (path === '/connections') return [{id:11,connection_name:'Home',consumer_number:'QA-1000',account_number:null,contract_number:null,bill_count:0}];
      if (path === '/connections/match') return {connection:{id:11,connection_name:'Home',consumer_number:'QA-1000'}};
      return [];
    });
    vi.mocked(post).mockResolvedValueOnce({
      file_name: 'bill.pdf', extraction_method: 'pdf_text', extracted_text: 'Private raw OCR text',
      fields: {
        billing_month: {value:'2026-01', confidence_status:'high'},
        consumer_number: {value:'QA-1000', confidence_status:'high'},
        units_consumed_kwh: {value:123.5, confidence_status:'high'},
        due_date: {value:'2026-02-01', confidence_status:'high'},
        previous_meter_reading: {value:1000, confidence_status:'high'},
      },
    });
    render(<MemoryRouter><App /></MemoryRouter>);
    expect(await screen.findByRole('option', {name:'Home'})).toBeTruthy();
    fireEvent.click((await screen.findAllByRole('link', {name:/Bill Management/}))[0]);
    expect(await screen.findByRole('heading', {name:'Read a bill'})).toBeTruthy();
    expect(screen.getByRole('heading', {name:'Bill calculator'})).toBeTruthy();
    expect(screen.getByRole('heading', {name:'Saved bill history'})).toBeTruthy();
    expect(screen.getByRole('heading', {name:'Compare bills'})).toBeTruthy();
    expect(document.querySelector('.tabs')).toBeNull();
    const file = new File(['sample'], 'bill.pdf', {type:'application/pdf'});
    fireEvent.change(document.querySelector('input[type="file"]'), {target:{files:[file]}});
    fireEvent.click(screen.getByRole('button', {name:'Extract values'}));
    expect(await screen.findByDisplayValue('2026-01')).toBeTruthy();
    expect(screen.getByDisplayValue('123.5')).toBeTruthy();
    const connectionSelect = screen.getByRole('combobox', {name:'Bill connection'});
    fireEvent.change(connectionSelect, {target:{value:'11'}});
    expect(connectionSelect.value).toBe('11');
    const consumerCheck = screen.getByRole('checkbox', {name:/confirm the Consumer Number/i});
    fireEvent.click(consumerCheck);
    expect(consumerCheck.checked).toBe(true);
    const saveButton = screen.getByRole('button', {name:'Confirm values and save to connection'});
    expect(saveButton.disabled).toBe(false);
    fireEvent.click(saveButton);
    await waitFor(() => expect(post).toHaveBeenLastCalledWith('/bills', expect.objectContaining({
      billing_month: expect.objectContaining({value:'2026-01', verification_status:'user_confirmed'}),
      connection_id: 11,
      extra_fields: expect.objectContaining({due_date: expect.objectContaining({value:'2026-02-01',verification_status:'user_confirmed'})}),
    })));
    const savedPayload = JSON.stringify(vi.mocked(post).mock.calls.at(-1));
    expect(savedPayload).not.toContain('Private raw OCR text');
    expect(savedPayload).not.toContain('source_line');
  });

  it('renders structured API validation errors as readable text', async () => {
    vi.mocked(post).mockRejectedValueOnce({response:{data:{detail:[{msg:'Input should be greater than or equal to 0'}]}}});
    render(<MemoryRouter><App /></MemoryRouter>);
    fireEvent.click((await screen.findAllByRole('link', {name:/Bill Management/}))[0]);
    const fields = document.querySelectorAll('.field-grid input[type="number"]');
    for (const field of fields) fireEvent.change(field, {target:{value:'0'}});
    fireEvent.change(fields[0], {target:{value:'-1'}});
    fireEvent.click(screen.getByRole('button', {name:'Calculate estimate'}));
    expect(await screen.findByText('Input should be greater than or equal to 0')).toBeTruthy();
  });

  it('renders assistant Markdown and keeps returned routing metadata before the answer', async () => {
    vi.mocked(get).mockImplementation(async (path) => {
      if (path === '/connections') return [{id:7,connection_name:'Synthetic QA',consumer_number:'DEMO-ONLY',bill_count:1}];
      if (path === '/dashboard') return {total_saved_bills:1,latest_bill:null,monthly_summary:[],monthly_trend_data:[],recent_bills:[]};
      return [];
    });
    vi.mocked(post).mockResolvedValueOnce({
      answer: '# Latest bill\n\n- 570 kWh consumed\n\n| Period | Total |\n| --- | ---: |\n| 2026-03 | Rs 28,270 |',
      selected_agent: 'bill_analysis',
      executed_tools: ['get_latest_confirmed_bill'],
      workflow_status: 'completed',
      thread_id: '2e5766c0-9399-4bd1-98fc-f47d78ae6eb7',
    });
    render(<MemoryRouter><App /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', {name:/Open WattWise assistant/}));
    const prompt = await screen.findByPlaceholderText('Write a message...');
    fireEvent.change(prompt, {target:{value:'Summarize my latest saved bill.'}});
    fireEvent.click(screen.getByRole('button', {name:'Send'}));

    expect(await screen.findByRole('heading', {name:'Latest bill'})).toBeTruthy();
    expect((await screen.findByRole('listitem')).textContent).toContain('570 kWh consumed');
    expect(screen.getByRole('table')).toBeTruthy();
    expect(screen.getByRole('cell', {name:'Rs 28,270'})).toBeTruthy();
    const assistantBubble = document.querySelector('.bubble.assistant');
    expect(assistantBubble.firstElementChild.getAttribute('aria-label')).toBe('Assistant routing');
    const routing = screen.getByLabelText('Assistant routing');
    expect(routing.textContent).toContain('Bill Analysis Agent');
    expect(routing.textContent).toContain('get_latest_confirmed_bill');
    expect(screen.getByLabelText('Include latest saved bill details').disabled).toBe(false);
    expect(screen.getByLabelText('Include a sanitized summary of saved history').disabled).toBe(false);
  });
});
