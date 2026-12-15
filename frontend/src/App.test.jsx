import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from './App.jsx';
import { get, post } from './services/api';
vi.mock('./services/api', () => ({ get: vi.fn(async path => path === '/dashboard' ? {total_saved_bills:0,latest_bill:null,monthly_summary:[],monthly_trend_data:[],recent_bills:[]} : []), post: vi.fn(async () => ({})), api: {patch: vi.fn(async () => ({})), delete: vi.fn(async () => ({})), defaults:{baseURL:'http://localhost'}}, apiErrorMessage: (error, fallback) => typeof error?.response?.data?.detail === 'string' ? error.response.data.detail : error?.response?.data?.detail?.map?.(item => item.msg).join('; ') || fallback }));
const storage = new Map();
describe('WattWise navigation', () => {
  beforeEach(() => {
    Object.defineProperty(globalThis, 'localStorage', {
      configurable:true,
      value:{
        getItem:key=>storage.get(key)??null,
        setItem:(key,value)=>storage.set(key,String(value)),
        removeItem:key=>storage.delete(key),
      },
    });
    storage.clear();
    vi.mocked(get).mockReset().mockImplementation(async (path) => path === '/dashboard' ? {total_saved_bills:0,latest_bill:null,monthly_summary:[],monthly_trend_data:[],recent_bills:[]} : []);
    vi.mocked(post).mockReset().mockResolvedValue({});
  });
  it('renders the dashboard and primary navigation', async () => {
    render(<MemoryRouter><App /></MemoryRouter>);
    expect(await screen.findByRole('heading', {name:'Your energy at a glance'})).toBeTruthy();
    expect(screen.getByRole('link', {name:/Bill Management/})).toBeTruthy();
    expect(screen.getByRole('link', {name:/Analyze/})).toBeTruthy();
    expect(screen.getByRole('link', {name:/Recommendations/})).toBeTruthy();
    expect(screen.getByRole('link', {name:/Consumer Prediction/})).toBeTruthy();
    expect(screen.getByRole('link', {name:/Future Bill Estimates/})).toBeTruthy();
    expect(screen.queryByRole('link', {name:/PDF reports/i})).toBeNull();
    expect(screen.queryByRole('heading', {name:'Connection overview'})).toBeNull();
    expect(screen.queryByRole('heading', {name:'Future Bill Estimates'})).toBeNull();
    expect(document.querySelector('.topbar-heading strong')).toBeNull();
    expect(document.querySelector('.dashboard-recent')).toBeNull();
    expect(document.querySelector('.dashboard-metrics .kpi').classList.contains('metric-count')).toBe(true);
    expect(screen.getByRole('heading', {name:'Monthly Electricity Usage'})).toBeTruthy();
    expect(screen.getByRole('heading', {name:'Monthly Bill Amount'})).toBeTruthy();
    expect(screen.getByRole('button', {name:/Open WattWise assistant/})).toBeTruthy();
  });

  it('hides internal demo provenance labels while retaining ordinary bill rows', async () => {
    vi.mocked(get).mockImplementation(async path => {
      if (path === '/connections') return [{id:11,connection_name:'Home'}];
      if (path === '/bills') return [
        {id:1,billing_period:'2026-01',provider:'Synthetic demo',units_consumed_kwh:120,is_demo:true,data_source:'synthetic_demo'},
        {id:2,billing_period:'2026-02',provider:'Example Power',units_consumed_kwh:100,is_demo:false,data_source:'confirmed_bill'},
      ];
      return [];
    });
    render(<MemoryRouter initialEntries={['/bills']}><App /></MemoryRouter>);

    expect(await screen.findByText('2026-01')).toBeTruthy();
    expect(screen.getAllByText('Example Power')).toHaveLength(2);
    expect(screen.queryByText(/DEMO DATA|Demo Bill|Demo Data|Synthetic/i)).toBeNull();
    fireEvent.click(screen.getByRole('button', {name:/Open WattWise assistant/}));
    expect(screen.queryByText(/DEMO DATA|Demo Bill|Demo Data|Synthetic/i)).toBeNull();
  });

  it('shows explicit zero metrics when the selected connection has no saved bills', async () => {
    vi.mocked(get).mockImplementation(async path => {
      if (path === '/connections') return [{id:11,connection_name:'Home'}];
      if (path === '/dashboard') return {
        total_saved_bills:0,latest_bill:null,monthly_trend_data:[],
      };
      if (path === '/analytics') return {bill_amount_trend_data:[]};
      return [];
    });
    render(<MemoryRouter><App /></MemoryRouter>);

    expect(await screen.findByRole('heading', {name:'Your energy at a glance'})).toBeTruthy();
    await waitFor(() => {
      expect([...document.querySelectorAll('.dashboard-metrics .kpi strong')].map(value => value.textContent)).toEqual([
        '0','Rs. 0','0 kWh','No bills yet',
      ]);
    });
  });

  it('waits for connection validation before requesting Analyze with a stored connection ID', async () => {
    window.localStorage.setItem('wattwise.activeConnectionId', '11');
    let resolveConnections;
    vi.mocked(get).mockImplementation(path => {
      if (path === '/connections') return new Promise(resolve => { resolveConnections = resolve; });
      if (path === '/analytics') return Promise.resolve({
        total_saved_bills:0,
        months_with_consumption:0,
        average_monthly_consumption_kwh:null,
        missing_periods:[],
        monthly_trend_data:[],
        bill_amount_trend_data:[],
        history_status:'No saved bill history yet.',
      });
      return Promise.resolve([]);
    });
    render(<MemoryRouter initialEntries={['/analyze']}><App /></MemoryRouter>);

    await waitFor(() => expect(resolveConnections).toBeTruthy());
    expect(vi.mocked(get).mock.calls.some(([path]) => path === '/analytics')).toBe(false);

    await act(async () => resolveConnections([{id:1,connection_name:'Home'}]));
    expect(await screen.findByText(/No confirmed bills yet/i)).toBeTruthy();
    expect(vi.mocked(get).mock.calls.filter(([path]) => path === '/analytics')).toHaveLength(1);
    expect(vi.mocked(get)).toHaveBeenCalledWith('/analytics', {params:{connection_id:1}});
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows the backend Analyze error separately from its empty state', async () => {
    vi.mocked(get).mockImplementation(async path => {
      if (path === '/connections') return [{id:1,connection_name:'Home'}];
      if (path === '/analytics') throw {response:{status:404,data:{detail:'Connection not found.'}}};
      return [];
    });
    render(<MemoryRouter initialEntries={['/analyze']}><App /></MemoryRouter>);

    expect((await screen.findByRole('alert')).textContent).toContain('Connection not found.');
    expect(screen.queryByRole('heading', {name:'Usage and bill history'})).toBeNull();
    expect(screen.queryByText(/No confirmed bills yet/i)).toBeNull();
  });

  it('shows connection loading and API error states without displaying an empty supplies state', async () => {
    let rejectConnections;
    let resolveUnassigned;
    vi.mocked(get).mockImplementation(path => {
      if (path === '/connections') return new Promise((resolve, reject) => { rejectConnections = reject; });
      if (path === '/connections/unassigned-bills') return new Promise(resolve => { resolveUnassigned = resolve; });
      return Promise.resolve([]);
    });
    render(<MemoryRouter initialEntries={['/connections']}><App /></MemoryRouter>);

    expect(await screen.findByText('Loading electricity supplies...')).toBeTruthy();
    expect(await screen.findByText('Loading bills without a connection...')).toBeTruthy();
    await act(async () => resolveUnassigned([]));
    await act(async () => rejectConnections({response:{status:503,data:{detail:'Connection service is unavailable.'}}}));
    expect((await screen.findByRole('alert')).textContent).toContain('Connection service is unavailable.');
    expect(screen.queryByText('No connections yet')).toBeNull();
    expect(screen.getByText('Electricity supplies are unavailable')).toBeTruthy();
  });

  it('handles connections identified without a consumer number in the bill selector', async () => {
    vi.mocked(get).mockImplementation(async path => {
      if (path === '/connections') return [{
        id:1,
        connection_name:'Metered Supply',
        consumer_number:null,
        primary_identifier_type:'Meter Number',
        primary_identifier_value:'MTR-2048',
      }];
      return [];
    });
    render(<MemoryRouter initialEntries={['/bills']}><App /></MemoryRouter>);

    fireEvent.change(document.querySelector('input[type="file"]'), {
      target:{files:[new File(['sample'], 'bill.pdf', {type:'application/pdf'})]},
    });
    fireEvent.click(screen.getByRole('button', {name:'Extract values'}));
    expect(await screen.findByRole('option', {name:'Metered Supply · 2048'})).toBeTruthy();
  });

  it('counts numeric dashboard metrics up from zero and transitions the billing period as text', async () => {
    const callbacks=[];
    const rafDescriptor=Object.getOwnPropertyDescriptor(window,'requestAnimationFrame');
    const cancelDescriptor=Object.getOwnPropertyDescriptor(window,'cancelAnimationFrame');
    Object.defineProperty(window,'requestAnimationFrame',{configurable:true,value:callback=>{callbacks.push(callback);return callbacks.length}});
    Object.defineProperty(window,'cancelAnimationFrame',{configurable:true,value:vi.fn()});
    const now=vi.spyOn(window.performance,'now').mockReturnValue(0);
    try {
      vi.mocked(get).mockImplementation(async path => {
        if(path==='/connections')return [{id:11,connection_name:'Home'}];
        if(path==='/dashboard')return {
          total_saved_bills:4,
          latest_bill:{total_payable:1234.56,units_consumed_kwh:123.45,billing_period:'2026-04'},
          monthly_trend_data:[],
        };
        if(path==='/analytics')return {bill_amount_trend_data:[]};
        return [];
      });
      render(<MemoryRouter><App /></MemoryRouter>);
      expect(await screen.findByText('2026-04')).toBeTruthy();

      const [bills,amount,usage,period]=document.querySelectorAll('.dashboard-metrics .kpi strong');
      await waitFor(()=>expect([bills.textContent,amount.textContent,usage.textContent]).toEqual(['0','Rs 0.00','0.00 kWh']));
      expect(period.querySelector('.metric-period-value').textContent).toBe('2026-04');
      expect(callbacks).toHaveLength(3);

      const firstFrames=callbacks.splice(0);
      await act(async()=>firstFrames.forEach(callback=>callback(325)));
      expect(Number(bills.textContent)).toBeGreaterThan(0);
      expect(Number(bills.textContent)).toBeLessThan(4);
      expect(callbacks).toHaveLength(3);

      const finalFrames=callbacks.splice(0);
      await act(async()=>finalFrames.forEach(callback=>callback(650)));
      await waitFor(()=>expect([bills.textContent,amount.textContent,usage.textContent]).toEqual(['4','Rs 1,234.56','123.45 kWh']));
    } finally {
      now.mockRestore();
      if(rafDescriptor)Object.defineProperty(window,'requestAnimationFrame',rafDescriptor);
      else delete window.requestAnimationFrame;
      if(cancelDescriptor)Object.defineProperty(window,'cancelAnimationFrame',cancelDescriptor);
      else delete window.cancelAnimationFrame;
    }
  });

  it('keeps analysis, recommendations, consumer prediction, and bill estimates on separate pages', async () => {
    vi.mocked(get).mockImplementation(async path => {
      if (path === '/connections') return [{id:11,connection_name:'Home',consumer_number:'QA-1000'}];
      if (path === '/analytics') return {bill_amount_trend_data:[],monthly_trend_data:[]};
      if (path === '/recommendations') return {general_suggestions:[]};
      return [];
    });
    vi.mocked(post).mockImplementation(async path => {
      if(path==='/predictions/consumption')return {
        status:'predicted',predicted_period:'2026-04',predicted_consumption_kwh:60,
        method:'Mean of the latest three consecutive confirmed months.',
      };
      if(path==='/bills/estimate')return {estimate:{
        units_consumed_kwh:60,per_unit_rate:2,electricity_charges:120,
        fixed_charges:0,taxes:0,adjustments:0,total_payable:120,
      },assumptions:'Based on the provided rate.'};
      return {};
    });
    render(<MemoryRouter initialEntries={['/future-bill-estimates']}><App /></MemoryRouter>);

    expect(await screen.findByRole('heading', {name:'Future Bill Estimates'})).toBeTruthy();
    expect(await screen.findByText('2026-04')).toBeTruthy();
    expect(screen.getByText('60.00 kWh')).toBeTruthy();
    expect(screen.getByRole('table').textContent).toContain('Enter a rate to calculate');
    fireEvent.change(screen.getByRole('spinbutton', {name:'Rate per kWh'}), {target:{value:'2'}});
    fireEvent.click(screen.getByRole('button', {name:'Calculate approximate bill'}));
    await waitFor(()=>expect(post).toHaveBeenCalledWith('/bills/estimate',expect.objectContaining({
      per_unit_rate:2,fixed_charges:null,taxes:null,adjustments:null,
    }),{params:{connection_id:11}}));
    expect(screen.getByRole('row', {name:/Approximate bill total/}).textContent).toContain('Rs 120.00');

    fireEvent.click(screen.getByRole('link', {name:/Analyze/}));
    expect(await screen.findByRole('heading', {name:'Analyze'})).toBeTruthy();
    expect(screen.getByRole('heading', {name:'Usage and bill history'})).toBeTruthy();
    expect(screen.queryByRole('heading', {name:/Future Bill Estimates/i})).toBeNull();
    fireEvent.click(screen.getByRole('link', {name:/Recommendations/}));
    expect(await screen.findByRole('heading', {name:'Recommendations'})).toBeTruthy();
    expect(screen.getByRole('heading', {name:'Patterns and guidance'})).toBeTruthy();
    fireEvent.click(screen.getByRole('link', {name:/Consumer Prediction/}));
    expect(await screen.findByRole('heading', {name:'Consumer Prediction'})).toBeTruthy();
    expect(screen.getByRole('heading', {name:'Plan ahead'})).toBeTruthy();
  });

  it('shows an explanatory empty state when confirmed history cannot support a prediction', async () => {
    vi.mocked(get).mockImplementation(async path => path === '/connections' ? [{id:11,connection_name:'Home'}] : []);
    vi.mocked(post).mockResolvedValue({status:'insufficient_records',explanation:'Save one more consecutive monthly bill.'});
    render(<MemoryRouter initialEntries={['/future-bill-estimates']}><App /></MemoryRouter>);

    expect(await screen.findByText('Not enough confirmed history')).toBeTruthy();
    expect(await screen.findByText('Save one more consecutive monthly bill.')).toBeTruthy();
    expect(screen.queryByRole('table')).toBeNull();
    expect(screen.queryByRole('spinbutton', {name:'Rate per kWh'})).toBeNull();
  });

  it('surfaces prediction API failures instead of showing an insufficient-history message', async () => {
    vi.mocked(get).mockImplementation(async path => path === '/connections' ? [{id:11,connection_name:'Home'}] : []);
    vi.mocked(post).mockRejectedValue(new Error('local prediction API unavailable'));
    render(<MemoryRouter initialEntries={['/future-bill-estimates']}><App /></MemoryRouter>);

    expect((await screen.findByRole('alert')).textContent).toContain('Could not load a future estimate');
    expect(screen.queryByText('Not enough confirmed history')).toBeNull();
  });

  it('redirects the retired reports URL to the dashboard', async () => {
    render(<MemoryRouter initialEntries={['/reports']}><App /></MemoryRouter>);
    expect(await screen.findByRole('heading', {name:'Your energy at a glance'})).toBeTruthy();
    expect(screen.queryByRole('heading', {name:/PDF reports/i})).toBeNull();
    expect(screen.queryByRole('link', {name:/PDF reports/i})).toBeNull();
  });

  it('redirects the old combined Insights URL to Analyze', async () => {
    render(<MemoryRouter initialEntries={['/insights']}><App /></MemoryRouter>);
    expect(await screen.findByRole('heading', {name:'Analyze'})).toBeTruthy();
    expect(screen.queryByRole('heading', {name:'Recommendations'})).toBeNull();
    expect(screen.queryByRole('heading', {name:'Consumer Prediction'})).toBeNull();
  });

  it('collapses navigation and opens the assistant without sending a request', async () => {
    render(<MemoryRouter><App /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', {name:'Collapse navigation'}));
    expect(screen.getByRole('button', {name:'Expand navigation'})).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name:/Open WattWise assistant/}));
    expect(screen.getByRole('dialog', {name:'Ask WattWise assistant'})).toBeTruthy();
    expect(screen.getByRole('textbox', {name:'Message to Ask WattWise'})).toBeTruthy();
    expect(post).not.toHaveBeenCalled();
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
    expect(screen.queryByRole('heading', {name:'Bill calculator'})).toBeNull();
    expect(screen.queryByRole('button', {name:'Calculate estimate'})).toBeNull();
    expect(screen.getByRole('heading', {name:'Saved bill history'})).toBeTruthy();
    expect(screen.getByRole('heading', {name:'Compare bills'})).toBeTruthy();
    expect(document.querySelector('.tabs')).toBeNull();
    expect(screen.queryByRole('navigation', {name:'Bill management sections'})).toBeNull();
    const file = new File(['sample'], 'bill.pdf', {type:'application/pdf'});
    fireEvent.change(document.querySelector('input[type="file"]'), {target:{files:[file]}});
    fireEvent.click(screen.getByRole('button', {name:'Extract values'}));
    expect(await screen.findByDisplayValue('2026-01')).toBeTruthy();
    expect(screen.getByDisplayValue('123.5')).toBeTruthy();
    const connectionSelect = screen.getByRole('combobox', {name:'Bill connection'});
    fireEvent.change(connectionSelect, {target:{value:'11'}});
    expect(connectionSelect.value).toBe('11');
    const consumerCheck = screen.getByRole('checkbox', {name:/confirm the Consumer \/ Reference \/ Account Number/i});
    fireEvent.click(consumerCheck);
    expect(consumerCheck.checked).toBe(true);
    const saveButton = screen.getByRole('button', {name:'Confirm values and save to connection'});
    expect(saveButton.disabled).toBe(false);
    const connectionLoadsBeforeSave = vi.mocked(get).mock.calls.filter(([path]) => path === '/connections').length;
    fireEvent.click(saveButton);
    await waitFor(() => expect(post).toHaveBeenLastCalledWith('/bills', expect.objectContaining({
      billing_month: expect.objectContaining({value:'2026-01', verification_status:'user_confirmed'}),
      connection_id: 11,
      extra_fields: expect.objectContaining({due_date: expect.objectContaining({value:'2026-02-01',verification_status:'user_confirmed'})}),
    })));
    await waitFor(() => expect(vi.mocked(get).mock.calls.filter(([path]) => path === '/connections').length).toBeGreaterThan(connectionLoadsBeforeSave));
    const savedPayload = JSON.stringify(vi.mocked(post).mock.calls.at(-1));
    expect(savedPayload).not.toContain('Private raw OCR text');
    expect(savedPayload).not.toContain('source_line');
    expect(screen.queryByRole('spinbutton', {name:'Units Consumed (kWh)'})).toBeNull();
  });

  it('shows and saves OCR-extracted zero consumption as zero', async () => {
    vi.mocked(get).mockImplementation(async path => {
      if (path === '/connections') return [{id:11,connection_name:'Home',consumer_number:'QA-1000',account_number:null,contract_number:null,bill_count:0}];
      if (path === '/connections/match') return {connection:{id:11,connection_name:'Home',consumer_number:'QA-1000'}};
      return [];
    });
    vi.mocked(post).mockResolvedValueOnce({
      file_name:'zero-units.pdf',
      fields:{
        billing_month:{value:'2026-01',confidence_status:'high'},
        consumer_number:{value:'QA-1000',confidence_status:'high'},
        units_consumed_kwh:{value:0,confidence_status:'high'},
      },
    });
    render(<MemoryRouter><App /></MemoryRouter>);
    fireEvent.click((await screen.findAllByRole('link', {name:/Bill Management/}))[0]);
    fireEvent.change(document.querySelector('input[type="file"]'), {
      target:{files:[new File(['sample'], 'zero-units.pdf', {type:'application/pdf'})]},
    });
    fireEvent.click(screen.getByRole('button', {name:'Extract values'}));

    const unitsInput = await screen.findByDisplayValue('0');
    expect(unitsInput.value).toBe('0');
    fireEvent.click(screen.getByRole('checkbox', {name:/confirm the Consumer/i}));
    fireEvent.click(screen.getByRole('button', {name:'Confirm values and save to connection'}));
    await waitFor(() => expect(post).toHaveBeenLastCalledWith('/bills', expect.objectContaining({
      units_consumed_kwh:{value:0,verification_status:'user_confirmed'},
    })));
    expect(await screen.findByText('Confirmed bill saved to the selected connection.')).toBeTruthy();
  });

  it('keeps genuinely missing OCR units blank and marked for review', async () => {
    vi.mocked(get).mockImplementation(async path => {
      if (path === '/connections') return [{id:11,connection_name:'Home',consumer_number:'QA-1000'}];
      if (path === '/connections/match') return {connection:{id:11,connection_name:'Home',consumer_number:'QA-1000'}};
      return [];
    });
    vi.mocked(post).mockResolvedValueOnce({
      file_name:'missing-units.pdf',
      fields:{
        billing_month:{value:'2026-01',confidence_status:'high'},
        consumer_number:{value:'QA-1000',confidence_status:'high'},
        units_consumed_kwh:{value:null,confidence_status:'not_found'},
      },
    });
    render(<MemoryRouter><App /></MemoryRouter>);
    fireEvent.click((await screen.findAllByRole('link', {name:/Bill Management/}))[0]);
    fireEvent.change(document.querySelector('input[type="file"]'), {
      target:{files:[new File(['sample'], 'missing-units.pdf', {type:'application/pdf'})]},
    });
    fireEvent.click(screen.getByRole('button', {name:'Extract values'}));

    await screen.findByText('Units Consumed (kWh)');
    const unitsInput = document.querySelector('.ocr-field.needs-review input');
    expect(unitsInput.value).toBe('');
    expect(unitsInput.getAttribute('aria-invalid')).toBe('true');
    expect(unitsInput.value).not.toBe('0');
  });

  it('displays saved zero consumption across dashboard, history, insights, comparison, and the dashboard report link', async () => {
    const zeroBill = {
      id:1,provider:'Example Power',billing_period:'2026-01',units_consumed_kwh:0,
      electricity_charges:0,total_payable:0,
    };
    const positiveBill = {
      id:2,provider:'Example Power',billing_period:'2026-02',units_consumed_kwh:10,
      electricity_charges:20,total_payable:24,
    };
    vi.mocked(get).mockImplementation(async path => {
      if (path === '/connections') return [{id:11,connection_name:'Home',consumer_number:'QA-1000',bill_count:2}];
      if (path === '/dashboard') return {
        total_saved_bills:2,latest_bill:zeroBill,recent_bills:[zeroBill],
        monthly_summary:[],monthly_trend_data:[{billing_period:'2026-01',units_consumed_kwh:0}],
      };
      if (path === '/bills') return [zeroBill,positiveBill];
      if (path === '/analytics') return {
        months_with_consumption:2,average_monthly_consumption_kwh:0,missing_periods:[],
        monthly_trend_data:[{billing_period:'2026-01',units_consumed_kwh:0,observed:true}],
        bill_amount_trend_data:[],yearly_summaries:[],
      };
      if (path === '/recommendations') return {personalized_observations:[],general_suggestions:[]};
      return [];
    });
    vi.mocked(post).mockImplementation(async path => path === '/bills/compare' ? {
      consumption_difference_kwh:10,consumption_percentage_change:null,
      electricity_charges_difference:20,total_payable_difference:24,
    } : {status:'insufficient_records'});
    render(<MemoryRouter><App /></MemoryRouter>);

    expect(await screen.findAllByText('0.00 kWh')).not.toHaveLength(0);
    fireEvent.click((await screen.findAllByRole('link', {name:/Bill Management/}))[0]);
    expect(await screen.findByText('0.00 kWh')).toBeTruthy();
    fireEvent.click(screen.getByRole('checkbox', {name:/2026-01/}));
    fireEvent.click(screen.getByRole('checkbox', {name:/2026-02/}));
    fireEvent.click(screen.getByRole('button', {name:'Compare selected'}));
    expect(await screen.findByText('10.00 kWh')).toBeTruthy();

    fireEvent.click(screen.getByRole('link', {name:/Analyze/}));
    expect(await screen.findByText('Average usage')).toBeTruthy();
    expect(screen.getAllByText('0.00 kWh').length).toBeGreaterThan(0);
    expect(screen.getByRole('heading', {name:'Usage and bill history'})).toBeTruthy();
    expect(screen.queryByRole('heading', {name:'Patterns and guidance'})).toBeNull();
    fireEvent.click(screen.getByRole('link', {name:/Recommendations/}));
    expect(await screen.findByRole('heading', {name:'Patterns and guidance'})).toBeTruthy();
    expect(screen.queryByRole('heading', {name:'Usage and bill history'})).toBeNull();
    fireEvent.click(screen.getByRole('link', {name:/Consumer Prediction/}));
    expect(await screen.findByRole('heading', {name:'Plan ahead'})).toBeTruthy();
    expect(screen.queryByRole('heading', {name:'Patterns and guidance'})).toBeNull();
    fireEvent.click(screen.getByRole('link', {name:/Dashboard/}));
    const reportLink = await screen.findByRole('link', {name:'Download PDF Report'});
    expect(reportLink.getAttribute('href')).toBe('http://localhost/reports/1/pdf?connection_id=11');
  });

  it('shows extracted payable values under their original labels', async () => {
    vi.mocked(get).mockImplementation(async path => path === '/connections' ? [] : []);
    vi.mocked(post).mockResolvedValueOnce({
      file_name: 'bill.pdf',
      warnings: ['Please verify low- or medium-confidence important fields: billing month.'],
      fields: {
        provider: {value:'Example Power', confidence_status:'low'},
        billing_month: {value:'2026-03', confidence_status:'medium'},
        reference_number: {value:'REF-123', confidence_status:'high'},
        units_consumed_kwh: {value:240, confidence_status:'high'},
        electricity_charges: {value:1200, confidence_status:'high'},
        amount_due: {value:1250, confidence_status:'high'},
        sales_tax: {value:null, confidence_status:'not_found'},
      },
    });
    render(<MemoryRouter><App /></MemoryRouter>);
    fireEvent.click((await screen.findAllByRole('link', {name:/Bill Management/}))[0]);
    fireEvent.change(document.querySelector('input[type="file"]'), {
      target:{files:[new File(['sample'], 'bill.pdf', {type:'application/pdf'})]},
    });
    fireEvent.click(screen.getByRole('button', {name:'Extract values'}));

    expect(await screen.findByDisplayValue('1250')).toBeTruthy();
    const readerFields = document.querySelector('.card .field-grid');
    expect(readerFields.textContent).toContain('Consumer / Reference / Account Number');
    expect(readerFields.textContent).toContain('Amount due');
    expect(readerFields.textContent).not.toContain('Total payable');
    expect(readerFields.querySelector('label[aria-invalid="true"]')).toBeNull();
    expect(readerFields.textContent).not.toContain('Invoice Number');
    expect(readerFields.textContent).not.toContain('Sales tax');
    expect(readerFields.querySelector('label.needs-review')).toBeTruthy();
    expect(screen.getByText(/Please verify low- or medium-confidence important fields/)).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', {name:/Billing month/}), {
      target:{value:'2026-04'},
    });
    expect(await screen.findByText('Bill details extracted. Review the values before saving.')).toBeTruthy();
    expect(document.querySelector('.ocr-warnings')).toBeNull();
    expect(readerFields.querySelector('label.needs-review')).toBeNull();
  });

  it('sends calculation questions through the WattWise assistant, not a Bill Management calculator', async () => {
    const question='My electricity bill is Rs. 15,000. Explain and calculate the bill details.';
    vi.mocked(post).mockResolvedValueOnce({answer:'Please provide units consumed and your per-unit rate.'});
    render(<MemoryRouter><App /></MemoryRouter>);
    expect(await screen.findByRole('heading', {name:'Your energy at a glance'})).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name:/Open WattWise assistant/}));
    fireEvent.change(screen.getByRole('textbox', {name:'Message to Ask WattWise'}), {target:{value:question}});
    fireEvent.click(screen.getByRole('button', {name:'Send'}));
    await waitFor(()=>expect(post).toHaveBeenCalledWith('/assistant/chat',expect.objectContaining({
      question,confirmed_bill_consent:false,historical_context_consent:false,
    })));
    expect(await screen.findByText('Please provide units consumed and your per-unit rate.')).toBeTruthy();
    expect(post).not.toHaveBeenCalledWith('/bills/calculate',expect.anything());
  });

  it('sends assistant consent flags without fetching or transmitting saved bill values', async () => {
    vi.mocked(get).mockImplementation(async path => {
      if(path==='/connections')return [{id:11,connection_name:'Home'}];
      if(path==='/dashboard')return {total_saved_bills:0,latest_bill:null,monthly_trend_data:[]};
      if(path==='/analytics')return {bill_amount_trend_data:[]};
      return [];
    });
    vi.mocked(post).mockResolvedValueOnce({answer:'Bill details are available after consent.'});
    render(<MemoryRouter><App /></MemoryRouter>);
    expect(await screen.findByRole('option',{name:'Home'})).toBeTruthy();
    fireEvent.click(screen.getByRole('button',{name:/Open WattWise assistant/}));
    fireEvent.click(screen.getByLabelText('Include latest saved bill details'));
    fireEvent.change(screen.getByRole('textbox',{name:'Message to Ask WattWise'}),{target:{value:'Explain my bill'}});
    fireEvent.click(screen.getByRole('button',{name:'Send'}));

    await waitFor(()=>expect(post).toHaveBeenCalledWith('/assistant/chat',expect.objectContaining({
      question:'Explain my bill',
      connection_id:11,
      confirmed_bill_consent:true,
    })));
    const requestBody=vi.mocked(post).mock.calls.at(-1)[1];
    expect(requestBody).not.toHaveProperty('confirmed_bill');
    expect(requestBody).not.toHaveProperty('historical_context');
    expect(vi.mocked(get).mock.calls.some(([path])=>path==='/bills')).toBe(false);
  });
});
