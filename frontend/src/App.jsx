import { useEffect, useState } from 'react';
import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom';
import { get, post, api, apiErrorMessage } from './services/api';
import { AmountChart, UsageChart } from './components/Charts';
import Assistant from './components/Assistant';
import ConnectionsPage from './components/ConnectionsPage';
import { ConnectionProvider, useConnections } from './context/ConnectionContext';

const money=v=>v==null?'—':new Intl.NumberFormat(undefined,{minimumFractionDigits:2,maximumFractionDigits:2}).format(v);
const monthLabel=v=>v||'—';
const identifierSuffix=value=>value?String(value).slice(-4):'Not provided';
const BILL_IDENTIFIER_FIELDS=['consumer_number','reference_number','account_number','contract_number','customer_number','customer_id','service_point_id','installation_number','premise_number'];
const BILL_PAYABLE_FIELDS=['total_payable','amount_due','amount_payable_before_due_date'];
function hasBillValue(field){return field?.value!==undefined&&field?.value!==null&&field?.value!==''}
const BILL_REVIEW_GROUPS=[[['billing_month'],'billing month'],[BILL_IDENTIFIER_FIELDS,'connection identifier'],[['units_consumed_kwh'],'units consumed'],[BILL_PAYABLE_FIELDS,'total payable']];
function fieldVerified(field){return field?.confidence_status==='high'||field?.verification_status==='user_confirmed'}
function billReviewIssues(extracted){return BILL_REVIEW_GROUPS.some(([names])=>{const values=names.map(name=>extracted?.[name]).filter(hasBillValue);return !values.length||!values.some(fieldVerified)})}
function billWarnings(extracted){const groups=BILL_REVIEW_GROUPS.map(([names,label])=>({label,values:names.map(name=>extracted?.[name]).filter(hasBillValue)}));const missing=groups.filter(group=>!group.values.length).map(group=>group.label);const uncertain=groups.filter(group=>group.values.length&&!group.values.some(fieldVerified)).map(group=>group.label);const other=(extracted?.warnings||[]).filter(warning=>!warning.startsWith('Important bill information was not found:')&&!warning.startsWith('Please verify low- or medium-confidence important fields:'));const warnings=[...other];if(missing.length)warnings.push(`Important bill information was not found: ${missing.join(', ')}. Review the document and fill these values in if known.`);if(uncertain.length)warnings.push(`Please verify low- or medium-confidence important fields: ${uncertain.join(', ')}.`);return warnings}
function billFieldNeedsReview(extracted,key){const names=BILL_PAYABLE_FIELDS.includes(key)?BILL_PAYABLE_FIELDS:BILL_IDENTIFIER_FIELDS.includes(key)?BILL_IDENTIFIER_FIELDS:[key];const values=names.map(name=>extracted?.[name]).filter(hasBillValue);return !values.length||!values.some(fieldVerified)}
function visibleBillFields(extracted,identifierKey){const payableKey=BILL_PAYABLE_FIELDS.find(key=>hasBillValue(extracted?.[key]))||'total_payable';const required=['provider','billing_month',identifierKey||'consumer_number','units_consumed_kwh','electricity_charges',payableKey];const optional=['meter_number','issue_date','due_date','previous_meter_reading','current_meter_reading','fixed_charges','other_charges','taxes','sales_tax','taxes_and_duties','electricity_duty','additional_surcharge','surcharge_phl','late_payment_surcharge','discounts','subsidies','adjustments','previous_balance','outstanding_balance','arrears'];return [...required,...optional.filter(key=>hasBillValue(extracted?.[key]))]}
function Shell({children}) {
  const {connections,selectedId,setSelectedId,loading,error:connectionError}=useConnections();
  const location=useLocation();
  const [collapsed,setCollapsed]=useState(false);
  useEffect(()=>{
    const readObservers=new Set();
    const uploadFor=target=>target instanceof Element?target.closest('.upload'):null;
    const onDragOver=event=>{
      const upload=uploadFor(event.target);
      if(!upload||!Array.from(event.dataTransfer?.types||[]).includes('Files'))return;
      event.preventDefault();
      upload.classList.add('is-dragging');
    };
    const onDragLeave=event=>{
      const upload=uploadFor(event.target);
      if(upload&&!(event.relatedTarget instanceof Node&&upload.contains(event.relatedTarget)))upload.classList.remove('is-dragging');
    };
    const onDrop=event=>{
      const upload=uploadFor(event.target);
      if(!upload)return;
      event.preventDefault();
      upload.classList.remove('is-dragging');
      const file=event.dataTransfer?.files?.[0];
      const input=upload.querySelector('input[type="file"]');
      if(!file||!input)return;
      const transfer=new DataTransfer();
      transfer.items.add(file);
      input.files=transfer.files;
      input.dispatchEvent(new Event('change',{bubbles:true}));
    };
    const onReadClick=event=>{
      const button=event.target instanceof Element?event.target.closest('.upload button'):null;
      const upload=button?.closest('.upload');
      if(!button||button.disabled||!upload)return;
      upload.classList.add('is-reading');
      const observer=new MutationObserver(()=>{
        if(!button.disabled||!button.isConnected){
          upload.classList.remove('is-reading');
          observer.disconnect();
          readObservers.delete(observer);
        }
      });
      readObservers.add(observer);
      observer.observe(button,{attributes:true,attributeFilter:['disabled']});
    };
    document.addEventListener('dragover',onDragOver);
    document.addEventListener('dragleave',onDragLeave);
    document.addEventListener('drop',onDrop);
    document.addEventListener('click',onReadClick,true);
    return ()=>{
      readObservers.forEach(observer=>observer.disconnect());
      document.removeEventListener('dragover',onDragOver);
      document.removeEventListener('dragleave',onDragLeave);
      document.removeEventListener('drop',onDrop);
      document.removeEventListener('click',onReadClick,true);
    };
  },[location.pathname]);
  return <div className={`shell page-${location.pathname==='/'?'dashboard':location.pathname.slice(1)}`}>
    <aside className={`sidebar${collapsed?' collapsed':''}`}>
      <div className="brand"><span className="brand-icon">W</span><span>Watt<span>Wise</span><small>ENERGY INTELLIGENCE</small></span></div>
      <button className="sidebar-toggle" type="button" aria-label={collapsed?'Expand navigation':'Collapse navigation'} aria-expanded={!collapsed} onClick={()=>setCollapsed(value=>!value)}>{collapsed?'→':'←'}</button>
      <div className="nav-label">WORKSPACE</div>
      <nav aria-label="Primary navigation">
        <NavLink to="/" end title="Dashboard"><b>⌂</b><span>Dashboard</span></NavLink>
        <NavLink to="/bills" title="Bill Management"><b>▤</b><span>Bill Management</span></NavLink>
        <NavLink to="/connections" title="Connections"><b>◉</b><span>Connections</span></NavLink>
        <NavLink to="/analyze" title="Analyze"><b>◒</b><span>Analyze</span></NavLink>
        <NavLink to="/recommendations" title="Recommendations"><b>✦</b><span>Recommendations</span></NavLink>
        <NavLink to="/consumer-prediction" title="Consumer Prediction"><b>↗</b><span>Consumer Prediction</span></NavLink>
        <NavLink to="/future-bill-estimates" title="Future Bill Estimates"><b>↗</b><span>Future Bill Estimates</span></NavLink>
      </nav>
      <div className="sidebar-bottom"><span className="status-dot"/>Local-only workspace</div>
    </aside>
    <main className={`main${collapsed?' sidebar-collapsed':''}`}>
      <header className="topbar">
        <div className="topbar-heading"><span className="breadcrumb">WATTWISE <span>/</span> WORKSPACE</span></div>
        <div className="profile">
          <label className="connection-selector-label">Connection
            <select aria-label="Active electricity connection" value={selectedId} onChange={event=>setSelectedId(event.target.value)} disabled={loading||!connections.length}>
              <option value="">{loading?'Loading connections…':'All / unassigned bills'}</option>
              {connections.map(item=><option key={item.id} value={item.id}>{item.connection_name}</option>)}
            </select>
          </label>
          <span className="workspace-state"><span className="status-dot"/>On this device</span>
        </div>
      </header>
      <div className="content">
        {connectionError&&<div className="notice error" role="alert">{connectionError}</div>}
        {children}
      </div>
      <footer>WattWise <span>·</span> Local electricity insights</footer>
    </main>
    <Assistant/>
  </div>;
}
function PageTitle({eyebrow,title,sub,actions}){return <div className="page-title"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{sub}</p></div>{actions}</div>}
function Card({title,sub,action,children,className='',id}){const anchors={'Read a bill':'bill-reader','Saved bill history':'bill-history','Compare bills':'compare-bills'};return <section id={id||anchors[title]} className={'card '+className}><div className="card-head"><div><h2>{title}</h2>{sub&&<p>{sub}</p>}</div>{action}</div>{children}</section>}
function Empty({children='No saved bill data yet.'}){return <div className="empty"><span>◌</span><strong>{children}</strong><small>Confirmed bill history will appear here.</small></div>}
function Loading(){return <div className="loading-state" role="status" aria-live="polite"><span className="spinner"/>Loading saved data...<span className="loading-skeleton" aria-hidden="true"><i/><i/></span></div>}
function Dashboard() {
  const {selectedId,activeConnection,loading:connectionsLoading,error:connectionError}=useConnections();
  const [data,setData]=useState(null);
  const [analysis,setAnalysis]=useState(null);
  const [err,setErr]=useState('');
  const [loading,setLoading]=useState(true);
  useEffect(()=>{
    let active=true;
    if(connectionsLoading){setLoading(true);return ()=>{active=false}}
    if(!selectedId){setData(null);setAnalysis(null);setLoading(false);return ()=>{active=false}}
    setErr('');
    setData(null);
    setAnalysis(null);
    setLoading(true);
    const params={connection_id:Number(selectedId)};
    Promise.all([get('/dashboard',{params}),get('/analytics',{params})])
      .then(([dashboard,analytics])=>{
        if(!active)return;
        setData(dashboard);
        setAnalysis(analytics);
      })
      .catch(error=>{if(active)setErr(apiErrorMessage(error,'Could not load dashboard data. Check the local API and try again.'))})
      .finally(()=>{if(active)setLoading(false)});
    return ()=>{active=false};
  },[selectedId,connectionsLoading]);
  const dashboardLoading=connectionsLoading||loading;
  const latest=data?.latest_bill;
  const noBills=data?.total_saved_bills===0;
  const reportHref=latest?.id&&selectedId?`${api.defaults.baseURL}/reports/${latest.id}/pdf?connection_id=${selectedId}`:null;
  const billingPeriod=noBills?'No bills yet':latest?.billing_period||'—';
  return <>
    <PageTitle eyebrow="ENERGY OVERVIEW" title="Your energy at a glance" sub={activeConnection?`A clear view of ${activeConnection.connection_name} and its saved bills.`:'Choose a connection to see its individual usage and bill history.'} actions={<div className="dashboard-actions">{reportHref&&<a className="button secondary" href={reportHref} download>Download PDF Report</a>}<NavLink className="button primary" to="/bills">＋ Upload a bill</NavLink></div>}/>
    {err&&<div className="notice error" role="alert">{err}</div>}
    <div className="kpi-grid dashboard-metrics">
      <KPI className="metric-count" label="Total Bills Saved" description='From saved bills' value={<CountUp value={data?.total_saved_bills??null}/>}/>
      <KPI className="metric-feature" label="Latest Bill Amount" description='From saved bills' value={<CountUp value={noBills?0:(latest?.total_payable??null)} prefix={noBills?'Rs. ':'Rs '} decimals={noBills?0:2}/>}/>
      <KPI className="metric-usage" label="Latest Usage" description='From saved bills' value={<CountUp value={noBills?0:(latest?.units_consumed_kwh??null)} decimals={noBills?0:2} suffix=" kWh"/>}/>
      <KPI className="metric-period" label="Latest Billing Period" description='From saved bills' value={<span key={billingPeriod} className="metric-period-value">{billingPeriod}</span>}/>
    </div>
    <div className="two-col dashboard-charts">
      <Card className="dashboard-chart-card" title="Monthly Electricity Usage" sub="Saved consumption (kWh)">
        {dashboardLoading ? <Loading/> : err||connectionError ? <div className="empty" role="status"><strong>Dashboard data is unavailable.</strong></div> : data?.monthly_trend_data?.length ? <UsageChart data={data.monthly_trend_data} showLegend/> : <Empty>No usage history for this connection yet.</Empty>}
      </Card>
      <Card className="dashboard-chart-card" title="Monthly Bill Amount" sub="Saved totals (Rs)">
        {dashboardLoading ? <Loading/> : err||connectionError ? <div className="empty" role="status"><strong>Dashboard data is unavailable.</strong></div> : analysis?.bill_amount_trend_data?.length ? <AmountChart data={analysis.bill_amount_trend_data} showLegend/> : <Empty>No bill totals recorded yet.</Empty>}
      </Card>
    </div>
  </>;
}
function CountUp({value,prefix='',suffix='',decimals=0}) {
  const [current,setCurrent]=useState(null);
  useEffect(()=>{
    if(value===null||value===undefined||value===''||!Number.isFinite(Number(value))){setCurrent(null);return}
    const target=Number(value);
    if(target===0){setCurrent(0);return}
    setCurrent(0);
    if(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches||typeof window.requestAnimationFrame!=='function'){setCurrent(target);return}
    const start=window.performance.now();
    let frame;
    const tick=now=>{
      const progress=Math.min(1,(now-start)/650);
      setCurrent(target*(1-(1-progress)*(1-progress)));
      if(progress<1)frame=window.requestAnimationFrame(tick);
    };
    frame=window.requestAnimationFrame(tick);
    return ()=>window.cancelAnimationFrame(frame);
  },[value]);
  const formatted=current===null?'—':new Intl.NumberFormat(undefined,{minimumFractionDigits:decimals,maximumFractionDigits:decimals}).format(current);
  return <span>{current===null?'':prefix}{formatted}{current===null?'':suffix}</span>;
}
function KPI({label,value,description='From confirmed bills',className=''}){return <div className={`kpi ${className}`}><span>{label}</span><strong>{value}</strong><small>{description}</small></div>}
function FutureBillEstimatesPage(){
  const {selectedId,activeConnection,loading:connectionsLoading,error:connectionError}=useConnections();
  const [prediction,setPrediction]=useState(null);
  const [predictionError,setPredictionError]=useState('');
  const [predictionLoading,setPredictionLoading]=useState(true);
  const [estimate,setEstimate]=useState(null);
  const [estimateError,setEstimateError]=useState('');
  const [rate,setRate]=useState('');
  const [extras,setExtras]=useState({fixed_charges:'',taxes:'',adjustments:''});

  useEffect(()=>{
    let active=true;
    setPrediction(null);
    setEstimate(null);
    setPredictionError('');
    setEstimateError('');
    if(!selectedId){
      setPredictionLoading(false);
      return ()=>{active=false};
    }
    setPredictionLoading(true);
    post('/predictions/consumption',{}, {params:{connection_id:Number(selectedId)}})
      .then(result=>{if(active)setPrediction(result)})
      .catch(error=>{if(active)setPredictionError(apiErrorMessage(error,'Could not load a future estimate from the local API.'))})
      .finally(()=>{if(active)setPredictionLoading(false)});
    return ()=>{active=false};
  },[selectedId]);

  async function calculateEstimate(event){
    event.preventDefault();
    if(!selectedId||prediction?.status!=='predicted')return;
    setEstimateError('');
    setEstimate(null);
    try{
      const result=await post('/bills/estimate',{
        per_unit_rate:Number(rate),
        ...Object.fromEntries(Object.entries(extras).map(([key,value])=>[key,value===''?null:Number(value)])),
      },{params:{connection_id:Number(selectedId)}});
      setEstimate(result);
    }catch(error){
      setEstimateError(apiErrorMessage(error,'Enter a rate and ensure a valid prediction is available.'));
    }
  }

  const canEstimate=prediction?.status==='predicted'&&prediction.predicted_period&&prediction.predicted_consumption_kwh!=null;
  const estimateRows=estimate?.estimate
    ? [['predicted_period',prediction.predicted_period],...Object.entries(estimate.estimate)]
    : [['predicted_period',prediction?.predicted_period],['units_consumed_kwh',prediction?.predicted_consumption_kwh],['total_payable',null]];
  const estimateLabels={
    predicted_period:'Predicted billing period',
    units_consumed_kwh:'Approximate consumption',
    per_unit_rate:'Rate per kWh',
    electricity_charges:'Energy charges',
    fixed_charges:'Fixed charges',
    taxes:'Taxes',
    adjustments:'Adjustments',
    total_payable:'Approximate bill total',
  };
  const formatEstimate=(key,value)=>{
    if(value==null)return key==='total_payable'?'Enter a rate to calculate':'Not calculated';
    if(key==='predicted_period')return value;
    if(key==='units_consumed_kwh')return `${money(value)} kWh`;
    if(key==='per_unit_rate')return `Rs ${money(value)} / kWh`;
    return `Rs ${money(value)}`;
  };

  return <>
    <PageTitle eyebrow="PREDICTIONS" title="Future Bill Estimates" sub={activeConnection?`Approximate usage and bill calculations for ${activeConnection.connection_name}.`:'Select a connection to view its estimates.'}/>
    {predictionError&&<div className="notice error" role="alert">{predictionError}</div>}
    {estimateError&&<div className="notice error" role="alert">{estimateError}</div>}
    {!selectedId&&!connectionsLoading&&!connectionError&&<div className="notice">Choose an electricity connection to view future estimates.</div>}
    {connectionsLoading||predictionLoading?<Loading/>:selectedId&&!predictionError&&(canEstimate
      ?<div className="future-estimates-page">
        <section className="future-estimate-output" aria-labelledby="estimate-output-heading">
          <div className="estimate-section-heading">
            <div><div className="eyebrow">APPROXIMATE</div><h2 id="estimate-output-heading">Estimate breakdown</h2></div>
            <p>Usage is predicted from confirmed bill history. A bill amount is shown only after you provide a rate.</p>
          </div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Estimate detail</th><th>Approximate value</th></tr></thead>
              <tbody>{estimateRows.map(([key,value])=><tr key={key} className={key==='total_payable'?'estimate-total-row':''}>
                <th scope="row">{estimateLabels[key]||key.replaceAll('_',' ')}</th>
                <td>{formatEstimate(key,value)}</td>
              </tr>)}</tbody>
            </table>
          </div>
          <p className="estimate-method">{prediction.method}</p>
          {prediction.reliability_warning&&<p className="estimate-warning">{prediction.reliability_warning}</p>}
        </section>
        <Card className="future-estimate-form" title="Calculate an approximate bill" sub="Enter the rate shown on your bill. Optional charges are included only when provided.">
          <form onSubmit={calculateEstimate}>
            <div className="field-grid">
              <label>Rate per kWh<input type="number" min="0" step="any" required value={rate} onChange={event=>setRate(event.target.value)}/></label>
              {Object.keys(extras).map(key=><label key={key}>{key.replaceAll('_',' ')} (optional)<input type="number" step="any" value={extras[key]} onChange={event=>setExtras({...extras,[key]:event.target.value})}/></label>)}
            </div>
            <button className="button primary">Calculate approximate bill</button>
          </form>
        </Card>
      </div>
      :selectedId?<div className="estimate-empty" role="status">
        <strong>Not enough confirmed history</strong>
        <small>{prediction?.explanation||'At least three recent consecutive confirmed billing months are needed for an estimate.'}</small>
      </div>:null)}
  </>;
}
function displayBillProvider(bill,history){return bill?.is_demo?(history.find(item=>!item.is_demo&&item.provider)?.provider||'?'):(bill?.provider||'?')}
function Bills(){const {selectedId,connections,refresh:refreshConnections,loading:connectionsLoading,error:connectionError}=useConnections();const [billConnectionId,setBillConnectionId]=useState(selectedId);const [consumerConfirmed,setConsumerConfirmed]=useState(false);const [identifierConflictConfirmed,setIdentifierConflictConfirmed]=useState(false);const [matchedConnection,setMatchedConnection]=useState(null);const [newConnectionName,setNewConnectionName]=useState('');const [files,setFiles]=useState(null),[reading,setReading]=useState(false),[extracted,setExtracted]=useState(null),[msg,setMsg]=useState(''),[history,setHistory]=useState([]),[historyError,setHistoryError]=useState(''),[historyLoading,setHistoryLoading]=useState(true),[search,setSearch]=useState(''),[selected,setSelected]=useState([]),[comparison,setComparison]=useState(null);const refresh=()=>{if(connectionsLoading)return;if(connectionError){setHistory([]);setHistoryError('');setHistoryLoading(false);return}if(!selectedId){setHistory([]);setHistoryError('');setHistoryLoading(false);return}setHistoryLoading(true);setHistoryError('');get('/bills',{params:{connection_id:Number(selectedId)}}).then(setHistory).catch(error=>setHistoryError(apiErrorMessage(error,'Could not load saved bills.'))).finally(()=>setHistoryLoading(false))};useEffect(()=>{setBillConnectionId(selectedId);setSelected([]);setComparison(null);refresh()},[selectedId,connectionsLoading,connectionError]);
 async function read(e){e.preventDefault();if(!files||reading)return;setMsg('');setReading(true);const d=new FormData();d.append('file',files);try{const result=await post('/bills/read',d);setExtracted({...result,...result.fields});setBillConnectionId(selectedId);setConsumerConfirmed(false);setIdentifierConflictConfirmed(false);setMatchedConnection(null);const identifierKeys=['consumer_number','reference_number','account_number','contract_number','customer_id','customer_number','service_point_id','installation_number','premise_number'];const key=identifierKeys.find(name=>result.fields?.[name]?.value&&result.fields[name].confidence_status!=='low');if(key)try{const match=await get('/connections/match',{params:{identifier_type:labels[key],identifier_value:result.fields[key].value,provider:result.fields.provider?.value||undefined}});if(match.connection){setMatchedConnection({...match.connection,matchedIdentifierKey:key});setBillConnectionId(String(match.connection.id))}}catch{/* User can still review and select a connection manually. */}}catch(err){setMsg(apiErrorMessage(err,'The local bill OCR request failed.'))}finally{setReading(false)}}
 const billIdentifierKey=matchedConnection?.matchedIdentifierKey||['consumer_number','reference_number','account_number','contract_number','customer_id','customer_number','service_point_id','installation_number','premise_number'].find(key=>String(extracted?.[key]?.value||'').trim());
 function edit(field,value){setExtracted(v=>{const next={...v,[field]:{...(v?.[field]||{}),value,verification_status:'user_confirmed'}};next.warnings=billWarnings(next);return next});if(['consumer_number','reference_number','account_number','contract_number','customer_id','customer_number','service_point_id','installation_number','premise_number'].includes(field)){setConsumerConfirmed(false);setMatchedConnection(null)}}
 async function createConnectionFromBill(){if(!consumerConfirmed){setMsg('Confirm the Consumer Number from the bill first.');return}const consumer=extracted?.consumer_number?.value;try{const created=await post('/connections',{connection_name:newConnectionName,consumer_number:String(consumer||''),account_number:extracted?.account_number?.value||null,contract_number:extracted?.contract_number?.value||null});await refreshConnections();setBillConnectionId(String(created.id));setMatchedConnection(created);setMsg('Connection created. Review and save the bill when ready.')}catch(e){setMsg(apiErrorMessage(e,'Could not create a connection from this bill.'))}}
 async function saveExtracted(){if(!consumerConfirmed){setMsg(`Confirm the ${labels[billIdentifierKey]||'connection identifier'} before assigning this bill.`);return}if(!billConnectionId){setMsg('Choose or create an electricity connection before saving this bill.');return}const chosen=connections.find(c=>String(c.id)===String(billConnectionId));const rawIdentifier=String(extracted?.[billIdentifierKey]?.value||'').trim();if(!rawIdentifier){setMsg('Enter a bill identifier before assigning this bill.');return}const normalized=value=>String(value||'').replace(/[^a-z0-9]/gi,'').toUpperCase();const selectedIdentifier=normalized(rawIdentifier);const mapped=({consumer_number:'consumer_number',account_number:'account_number',contract_number:'contract_number'})[billIdentifierKey];const storedIdentifier=mapped?chosen?.[mapped]:chosen?.identifiers?.find(item=>item.identifier_type===labels[billIdentifierKey])?.identifier_value;if(storedIdentifier&&normalized(storedIdentifier)!==selectedIdentifier){setMsg(`The confirmed ${labels[billIdentifierKey]} does not match this connection. Select the matching connection or correct the OCR value.`);return}const account=normalized(extracted?.account_number?.value),chosenAccount=normalized(chosen?.account_number);const contract=normalized(extracted?.contract_number?.value),chosenContract=normalized(chosen?.contract_number);if(((account&&chosenAccount&&account!==chosenAccount)||(contract&&chosenContract&&contract!==chosenContract))&&!identifierConflictConfirmed){setMsg('An Account or Contract Number differs from this connection. Review the warning and confirm the assignment explicitly.');return}try{const core=['provider','billing_month','units_consumed_kwh','electricity_charges','fixed_charges','taxes','adjustments','total_payable'];const numericCore=new Set(['units_consumed_kwh','electricity_charges','fixed_charges','taxes','adjustments','total_payable']);const payload={connection_id:Number(billConnectionId),extra_fields:{}};for(const key of core){const field=extracted?.[key];if(field){const raw=field.value;const value=numericCore.has(key)?(raw===''||raw==null?null:Number(raw)):raw;payload[key]={value,verification_status:'user_confirmed'}}}const identifiers=new Set(['consumer_number','account_number','contract_number']);for(const key of fields){if(core.includes(key)||identifiers.has(key))continue;const field=extracted?.[key];if(field)payload.extra_fields[key]={value:field.value,verification_status:'user_confirmed'}}await post('/bills',payload);setMsg('Confirmed bill saved to the selected connection.');setExtracted(null);await refreshConnections();refresh()}catch(e){setMsg(apiErrorMessage(e,'Could not save bill. Confirm period and usage first.'))}}
 async function compare(){if(selected.length!==2)return;if(!selectedId){setMsg('Select a connection before comparing bills.');return}try{setComparison(await post('/bills/compare',{previous_bill_id:Number(selected[0]),current_bill_id:Number(selected[1]),connection_id:Number(selectedId)}))}catch(e){setMsg(apiErrorMessage(e,'Could not compare those bills.'))}}
 async function remove(id){if(!window.confirm('Delete this saved bill? This cannot be undone.'))return;try{await api.delete(`/bills/${id}?confirm=true&connection_id=${selectedId}`);await refreshConnections();refresh()}catch(error){setMsg(apiErrorMessage(error,'Could not delete this bill.'))}}
 const fields=['provider','billing_month','consumer_number','reference_number','account_number','contract_number','customer_number','customer_id','service_point_id','installation_number','premise_number','invoice_number','meter_number','issue_date','reading_date','due_date','previous_billing_date','current_billing_date','consumption_period','units_consumed_kwh','previous_meter_reading','current_meter_reading','electricity_charges','previous_balance','other_charges','arrears','additional_surcharge','surcharge_phl','electricity_duty','sales_tax','taxes_and_duties','taxes','fixed_charges','discounts','subsidies','outstanding_balance','amount_due','amount_payable_before_due_date','amount_payable_after_due_date','late_payment_surcharge','adjustments','total_payable'];const labels={provider:'Provider',billing_month:'Billing month',consumer_number:'Consumer / Reference / Account Number',reference_number:'Consumer / Reference / Account Number',account_number:'Consumer / Reference / Account Number',contract_number:'Contract Number',customer_number:'Customer Number',customer_id:'Customer ID',service_point_id:'Service Point ID',installation_number:'Installation Number',premise_number:'Premise Number',invoice_number:'Invoice Number',meter_number:'Meter Number',issue_date:'Issue Date',reading_date:'Reading Date',due_date:'Due Date',previous_billing_date:'Previous billing date',current_billing_date:'Current billing date',consumption_period:'Consumption period',units_consumed_kwh:'Units Consumed (kWh)',previous_meter_reading:'Previous meter reading',current_meter_reading:'Current meter reading',electricity_charges:'Electricity Charges',previous_balance:'Previous balance',additional_surcharge:'Additional surcharge',surcharge_phl:'Surcharge (PHL)',electricity_duty:'Electricity duty',sales_tax:'Sales tax',taxes_and_duties:'Taxes and duties',fixed_charges:'Fixed charges',discounts:'Discounts',subsidies:'Subsidies',taxes:'Taxes',outstanding_balance:'Outstanding balance',amount_due:'Amount due',amount_payable_before_due_date:'Amount payable within due date',amount_payable_after_due_date:'Amount payable after due date',late_payment_surcharge:'Late payment surcharge',adjustments:'Adjustments',total_payable:'Total payable'};
 return <>
  <PageTitle eyebrow="BILL WORKSPACE" title="Bill Management" sub="Read, review, and compare your electricity bills."/>
  {msg&&<div className="notice">{msg}<button className="icon-btn" onClick={()=>setMsg('')}>×</button></div>}
  <Card title="Read a bill" sub="OCR runs locally. Review and confirm each value before saving.">
    <form className="upload" onSubmit={read}>
      <input type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" onChange={e=>setFiles(e.target.files?.[0])}/>
      <small>PDF, JPG or PNG · Maximum 10 MB</small>
      <button className="button primary" disabled={!files||reading}>{reading?'Reading bill...':'Extract values'}</button>
    </form>
    {extracted&&<>
      {extracted.warnings?.length>0&&<ul className="ocr-warnings">{extracted.warnings.map((warning,index)=><li key={index}>{warning}</li>)}</ul>}
      {!extracted.warnings?.length&&!billReviewIssues(extracted)&&<div className="ocr-success" role="status">Bill details extracted. Review the values before saving.</div>}
      <div className="field-grid">{visibleBillFields(extracted,billIdentifierKey).map(key=>{
        const required=['billing_month','units_consumed_kwh',...BILL_PAYABLE_FIELDS,billIdentifierKey||'consumer_number'].includes(key);
        const needsReview=required&&billFieldNeedsReview(extracted,key);
        return <label key={key} className={needsReview?'ocr-field needs-review':'ocr-field'}>
          <span>{labels[key]}</span>
          <input aria-invalid={needsReview} value={extracted[key]?.value??''} onChange={event=>edit(key,event.target.value)}/>
          {needsReview&&<small>Verify this important value before saving.</small>}
        </label>;
      })}</div>
      <details className="ocr-review"><summary>Show extracted text for manual review</summary><pre>{extracted.extracted_text||'No readable text was found in this document.'}</pre></details>
      <div className="reader-assignment">
        <label>Save bill under<select aria-label="Bill connection" value={billConnectionId} onChange={event=>setBillConnectionId(event.target.value)}>
          <option value="">Choose a connection</option>
          {connections.map(connection=><option key={connection.id} value={connection.id}>{connection.connection_name} · {identifierSuffix(connection.primary_identifier_value||connection.consumer_number)}</option>)}
        </select></label>
        {matchedConnection&&<div className="match-suggestion">
          <span>Possible {labels[matchedConnection.matchedIdentifierKey]||'identifier'} match: <b>{matchedConnection.connection_name}</b> · {identifierSuffix(matchedConnection.primary_identifier_value||matchedConnection.consumer_number)}</span>
          <button type="button" className="button secondary" onClick={()=>setBillConnectionId(String(matchedConnection.id))}>Use suggested connection</button>
        </div>}
        <label className="consent"><input type="checkbox" checked={consumerConfirmed} onChange={event=>setConsumerConfirmed(event.target.checked)}/> I checked and confirm the {labels[billIdentifierKey]||'connection identifier'} shown above.</label>
        {(()=>{
          const connection=connections.find(item=>String(item.id)===String(billConnectionId));
          const account=String(extracted.account_number?.value||'').replace(/[^a-z0-9]/gi,'').toUpperCase();
          const knownAccount=String(connection?.account_number||'').replace(/[^a-z0-9]/gi,'').toUpperCase();
          const contract=String(extracted.contract_number?.value||'').replace(/[^a-z0-9]/gi,'').toUpperCase();
          const knownContract=String(connection?.contract_number||'').replace(/[^a-z0-9]/gi,'').toUpperCase();
          return ((account&&knownAccount&&account!==knownAccount)||(contract&&knownContract&&contract!==knownContract))
            ?<label className="identifier-warning consent"><input type="checkbox" checked={identifierConflictConfirmed} onChange={event=>setIdentifierConflictConfirmed(event.target.checked)}/> Account or Contract Number differs from this connection. I reviewed the bill and confirm this assignment.</label>
            :null;
        })()}
        {consumerConfirmed&&!matchedConnection&&extracted.consumer_number?.value&&<div className="create-from-bill">
          <label>New connection name<input placeholder="For example, Home" value={newConnectionName} onChange={event=>setNewConnectionName(event.target.value)}/></label>
          <button type="button" className="button secondary" disabled={!newConnectionName.trim()||!extracted.consumer_number?.value} onClick={createConnectionFromBill}>Create connection from confirmed bill</button>
        </div>}
        <button className="button primary" disabled={!consumerConfirmed||!billConnectionId} onClick={saveExtracted}>Confirm values and save to connection</button>
      </div>
    </>}
  </Card>
  <Card title="Saved bill history" sub='Saved bill records for this connection.' action={<input className="search" placeholder="Search period or provider" value={search} onChange={event=>setSearch(event.target.value)}/>}>
    {connectionsLoading||historyLoading?<Loading/>:connectionError||historyError?<div className="empty" role="alert"><strong>Saved bill history is unavailable</strong><small>{historyError||'Check the connection error above and try again.'}</small></div>:history.filter(bill=>`${bill.billing_period} ${displayBillProvider(bill,history)}`.toLowerCase().includes(search.toLowerCase())).length
      ?<div className="table-wrap"><table><thead><tr><th>Period</th><th>Provider</th><th>Usage</th><th>Electricity</th><th>Total</th><th></th></tr></thead>
        <tbody>{history.filter(bill=>`${bill.billing_period} ${displayBillProvider(bill,history)}`.toLowerCase().includes(search.toLowerCase())).map(bill=><tr key={bill.id}>
          <td>{bill.billing_period}</td><td>{displayBillProvider(bill,history)}</td><td>{money(bill.units_consumed_kwh)} kWh</td>
          <td>{bill.electricity_charges==null?'—':`Rs ${money(bill.electricity_charges)}`}</td>
          <td>{bill.total_payable==null?'—':`Rs ${money(bill.total_payable)}`}</td>
          <td><a className="text-link" href={`${api.defaults.baseURL}/reports/${bill.id}/pdf?connection_id=${selectedId}`} target="_blank" rel="noreferrer">PDF</a><button className="link-button danger" onClick={()=>remove(bill.id)}>Delete</button></td>
        </tr>)}</tbody></table></div>:<Empty/>}
  </Card>
  <Card title="Compare bills" sub="Select two saved bills from this connection to compare observed amounts and usage.">
    <div className="compare-select">{history.map(bill=><label className="check-row" key={bill.id}>
      <input type="checkbox" checked={selected.includes(String(bill.id))} onChange={event=>setSelected(event.target.checked?[...selected,String(bill.id)].slice(-2):selected.filter(id=>id!==String(bill.id)))}/>
      {bill.billing_period} · {money(bill.units_consumed_kwh)} kWh
    </label>)}</div>
    <button className="button primary" disabled={selected.length!==2} onClick={compare}>Compare selected</button>
    {comparison&&<div className="result">
      <div><span>Consumption difference</span><b>{money(comparison.consumption_difference_kwh)} kWh</b></div>
      <div><span>Usage change</span><b>{comparison.consumption_percentage_change==null?'Unavailable':`${money(comparison.consumption_percentage_change)}%`}</b></div>
      <div><span>Electricity charge difference</span><b>{comparison.electricity_charges_difference==null?'Unavailable':`Rs ${money(comparison.electricity_charges_difference)}`}</b></div>
      <div><span>Total bill difference</span><b>{comparison.total_payable_difference==null?'Unavailable':`Rs ${money(comparison.total_payable_difference)}`}</b></div>
      {comparison.provider_warning&&<p className="muted">{comparison.provider_warning}</p>}
      <UsageChart data={history.filter(bill=>selected.includes(String(bill.id))).map(bill=>({billing_period:bill.billing_period,units_consumed_kwh:bill.units_consumed_kwh}))} height={190} color="var(--chart-comparison)"/>
    </div>}
  </Card>
 </>;
}
const insightRequests={
  analyze:connectionId=>get('/analytics',{params:{connection_id:connectionId}}),
  recommendations:connectionId=>get('/recommendations',{params:{connection_id:connectionId}}),
  prediction:connectionId=>post('/predictions/consumption',{}, {params:{connection_id:connectionId}}),
};
const insightPageInfo={
  analyze:{title:'Analyze',eyebrow:'ANALYZE'},
  recommendations:{title:'Recommendations',eyebrow:'RECOMMENDATIONS'},
  prediction:{title:'Consumer Prediction',eyebrow:'CONSUMER PREDICTION'},
};
function InsightFeaturePage({feature}){
  const {selectedId,activeConnection,loading:connectionsLoading,error:connectionError}=useConnections();
  const [data,setData]=useState(null);
  const [error,setError]=useState('');
  const [loading,setLoading]=useState(true);
  const page=insightPageInfo[feature];

  useEffect(()=>{
    let active=true;
    setError('');
    setData(null);
    if(connectionsLoading){
      setLoading(true);
      return ()=>{active=false};
    }
    if(!selectedId){
      setLoading(false);
      return ()=>{active=false};
    }
    setLoading(true);
    insightRequests[feature](Number(selectedId))
      .then(result=>{if(active)setData(result)})
      .catch(error=>{if(active)setError(apiErrorMessage(error,`Could not load ${page.title.toLowerCase()} from the API.`))})
      .finally(()=>{if(active)setLoading(false)});
    return ()=>{active=false};
  },[selectedId,feature,page.title,connectionsLoading]);

  return <>
    <PageTitle eyebrow={page.eyebrow} title={page.title} sub={activeConnection?`For ${activeConnection.connection_name}, using saved bill data.`:'Select an electricity connection to view this feature.'}/>
    {error&&<div className="notice error" role="alert">{error}</div>}
    {!selectedId&&!connectionsLoading&&!connectionError&&<div className="notice">Choose an electricity connection to view this information. Each connection is kept separate.</div>}
    {loading?<Loading/>:null}
    {!loading&&selectedId&&!error&&feature==='analyze'&&<AnalyzeContent analysis={data}/>}
    {!loading&&selectedId&&!error&&feature==='recommendations'&&<RecommendationsContent recommendations={data}/>}
    {!loading&&selectedId&&!error&&feature==='prediction'&&<PredictionContent prediction={data}/>}
  </>;
}
function AnalyzeContent({analysis}){
  const noBills=analysis?.total_saved_bills===0;
  return <div className="insights-workspace">
    <section className="insight-section" aria-labelledby="analysis-heading">
      <div className="insight-section-heading">
        <h2 id="analysis-heading">Usage and bill history</h2>
        <p>{analysis?.history_status||'Based on saved bills for this connection.'}</p>
      </div>
      {noBills&&<div className="notice" role="status">No confirmed bills yet. Add a bill to see this connection’s usage and bill trends.</div>}
      <div className="kpi-grid">
        <KPI label="Saved months" description='From saved bills' value={analysis?.months_with_consumption??'—'}/>
        <KPI label="Average usage" description='From saved bills' value={analysis?`${money(analysis.average_monthly_consumption_kwh)} kWh`:'—'}/>
        <KPI label="Missing periods" description='In saved history' value={analysis?.missing_periods?.length??'—'}/>
      </div>
      <div className="two-col">
        <Card title="Monthly usage" sub='Saved consumption only'>
          {analysis?.monthly_trend_data?.length?<UsageChart data={analysis.monthly_trend_data}/>:<Empty>No usage history for this connection yet.</Empty>}
        </Card>
        <Card title="Bill amount trend" sub="Only totals present in saved records">
          {analysis?.bill_amount_trend_data?.length?<AmountChart data={analysis.bill_amount_trend_data}/>:<Empty>No bill totals recorded yet.</Empty>}
        </Card>
      </div>
      {analysis?.yearly_summaries?.length>0&&<Card title="Yearly consumption">
        <div className="table-wrap"><table><thead><tr><th>Year</th><th>Observed kWh</th><th>Observed months</th><th>Status</th></tr></thead>
          <tbody>{analysis.yearly_summaries.map(year=><tr key={year.year}><td>{year.year}</td><td>{money(year.observed_total_kwh)}</td><td>{year.observed_months}/12</td><td>{year.complete_year?'Complete':'Partial observed total'}</td></tr>)}</tbody>
        </table></div>
      </Card>}
    </section>
  </div>;
}
function RecommendationsContent({recommendations}){
  const suggestions=[
    ...(recommendations?.personalized_observations||[]),
    ...(recommendations?.general_suggestions||[]),
  ];
  return <div className="insights-workspace">
    <section className="insight-section" aria-labelledby="recommendations-heading">
      <div className="insight-section-heading">
        <h2 id="recommendations-heading">Patterns and guidance</h2>
        <p>{recommendations?.history_status||'Suggestions use the bill history available for this connection.'}</p>
      </div>
      {suggestions.length?<div className="recommendations">{suggestions.map((item,index)=><article key={`${item.kind||'suggestion'}-${index}`}>
        <span className="rec-icon">{item.kind==='personalized'?'↗':'✦'}</span>
        <div><b>{item.title}</b><p>{item.message}</p>{item.reason&&<small>{item.reason}</small>}</div>
      </article>)}</div>:<Empty>No recommendations available for this bill history.</Empty>}
    </section>
  </div>;
}
function PredictionContent({prediction}){
  return <div className="insights-workspace">
    <section className="insight-section" aria-labelledby="prediction-heading">
      <div className="insight-section-heading">
        <h2 id="prediction-heading">Plan ahead</h2>
        <p>Predictions are estimates based on this connection’s saved bills.</p>
      </div>
      <Card title="Consumption prediction">
        <div className="prediction">
          <span className="eyebrow">{prediction?.method}</span>
          {prediction?.status==='predicted'?<>
            <strong>{money(prediction.predicted_consumption_kwh)} <small>kWh</small></strong>
            <p>Estimated for {prediction.predicted_period}</p>
            <small>{prediction.explanation} {prediction.reliability_warning}</small>
          </>:<>
            <strong>Not enough history</strong>
            <p>{prediction?.explanation||'Save at least three consecutive monthly bills to estimate usage.'}</p>
          </>}
        </div>
      </Card>
    </section>
  </div>;
}
export default function App(){return <ConnectionProvider><Shell><Routes><Route path="/" element={<Dashboard/>}/><Route path="/bills" element={<Bills/>}/><Route path="/connections" element={<ConnectionsPage/>}/><Route path="/insights" element={<Navigate to="/analyze" replace/>}/><Route path="/analyze" element={<InsightFeaturePage feature="analyze"/>}/><Route path="/recommendations" element={<InsightFeaturePage feature="recommendations"/>}/><Route path="/consumer-prediction" element={<InsightFeaturePage feature="prediction"/>}/><Route path="/future-bill-estimates" element={<FutureBillEstimatesPage/>}/><Route path="/reports" element={<Navigate to="/" replace/>}/><Route path="*" element={<Dashboard/>}/></Routes></Shell></ConnectionProvider>}
