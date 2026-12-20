# -*- coding: utf-8 -*-
"""Собирает skc/index.html: стили и код графика берутся из страницы форекса (fx_index.html), остальное своё.
Запуск: python3 build_index.py fx_index.html index.html"""
import sys, re

src = open(sys.argv[1], encoding="utf-8").read()
j = src.find("<script")
head = src[:src.find("<title>")]
style = src[src.find("<style>"):src.find("</style>") + 8]
L = src[j:].split("\n")


def seg(a, b): return "\n".join(L[a:b])


def must(s, old, new):
    assert old in s, "anchor not found: " + old[:80]
    return s.replace(old, new, 1)


# --- кусок 1: утилиты (h, fp, sg, cls, usd, px, tm, dt, side) и графики
util = seg(3, 13)                       # h..side
chart1 = seg(45, 46) + "\n" + seg(47, 56)          # IVMS, CH vars, chanAt, clampLim, fitView
chart1 = chart1.replace("{'1s':1000,'1m':60000", "{'1m':60000")
chart2 = seg(56, 61)                    # INV, ckey, loadView, saveView, saveSoon
chart3 = seg(67, 68)                    # closeChart
chart4 = seg(90, 91)                    # xlab
chart5 = seg(168, 169)                  # priceAtY
chart6 = seg(185, 251)                  # tickChart ... pointer handlers (buildChartHead убран ниже)
# убираем из chart6 setInterval/reqCandles и buildChartHead (определяем свои)
a = chart6.find("function buildChartHead")
b = chart6.find("(function(){")
chart6 = chart6[:a] + chart6[b:]
draw = seg(251, 332)
# SK-рисунок: показывать и закрытые сделки (линия и уровень, которые использовались)
draw = must(draw, "for(const G of (CH.sk.sigs||[])){if(G.st==='closed')continue;", "for(const G of (CH.sk.sigs||[])){")
draw = must(draw, "(G.st==='open'?' в позиции':' ждёт')", "(G.st==='open'?' в позиции':G.st==='closed'?' закрыта':' ждёт')")
# убрать блок линий регрессии
r0 = draw.find("if(CH.rg){let ly=0;")
r1 = draw.find("for(const tt of [[CH.t_pl")
assert r0 > 0 and r1 > r0
draw = draw[:r0] + draw[r1:]
draw = must(draw, "👻 Теневая позиция ещё идёт", "Позиция SK идёт")
draw = draw.replace("обновится при повторном открытии", "")
draw = must(draw, "[G.tp,'цель 2R','#26a69a']", "[G.tp,'цель '+(Math.abs(G.tp-G.entry)/Math.max(1e-12,Math.abs(G.entry-G.stop))).toFixed(1)+'R','#26a69a']")
draw = must(draw, "'уровень ×'+V.n", "'уровень · '+V.n+' '+(V.n%10>=2&&V.n%10<=4&&(V.n<10||V.n>20)?'касания':'касаний')")

mine = r"""
const S={items:[],card:null,px:{},t:0,off:0,q:0};
const SCN={A:'отскок вверх от поддержки',C:'отскок вниз от сопротивления',B:'пробой вниз и ретест',D:'пробой вверх и ретест'};
function dirty(){if(!S.q){S.q=1;requestAnimationFrame(()=>{S.q=0;try{render();drawChart()}catch(e){console.error(e)}})}}
function toast(t,ok){const e=$('#toast');e.textContent=t;e.style.borderColor=ok?'#2ebd85':'#f6465d';e.hidden=false;clearTimeout(toast.t);toast.t=setTimeout(()=>e.hidden=true,3500)}
function ordConfirm(){}function finishDrag(){if(CH)CH.drag=null}
function dts(ms){const d=new Date(ms);return d.toLocaleDateString('ru-RU',{day:'2-digit',month:'2-digit'})+' '+d.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'})}

/* ---------- данные ---------- */
async function poll(){
  try{const r=await fetch('/api/state',{cache:'no-store'});const m=await r.json();S.t=Date.now();if(m.srv)S.off=m.srv-Date.now();
    S.items=m.items||[];S.card=m.card||null;S.px=m.px||{};S.eng=m.eng||0;$('#msg').hidden=true;$('#main').hidden=false;tickChart();dirty()}
  catch(e){$('#conn').textContent='нет связи';$('#dot').className='dot'}
}
setInterval(poll,5000);poll();setInterval(dirty,1000);
function reqCandles(){
  if(!CH)return;const my=CH.rid=++rid;let u='/api/candles?sym='+usd(CH.sym)+'&iv='+CH.iv+'&lim='+CH.lim;
  if(CH.closed)u+='&end='+Math.min(CH.t_out+40*IVMS[CH.iv],Date.now()+S.off);
  fetch(u,{cache:'no-store'}).then(r=>r.json()).then(m=>{if(!CH||my!==CH.rid)return;CH.loading=0;if(m.err||!m.c){CH.err=1;return}CH.err=0;CH.cs=m.c;CH.ok=1;CH.fresh=Date.now()}).catch(()=>{if(CH&&my===CH.rid){CH.loading=0;CH.err=1}})
}
setInterval(()=>{if(CH&&!CH.closed&&!CH.loading)reqCandles()},20000);

/* ---------- график сделки ---------- */
function skCtx(x){
  const k=x.sk||{};
  return {d:k.ds||{lines:[],levels:[],piv:[]},sigs:[{id:x.id,sc:x.sc,dir:x.side==='long'?1:-1,line:k.line,lvl:k.lvl,t_ev:k.t_ev,t_sig:x.t_sig,t_in:x.t_in,entry:x.entry,fp:x.entry,stop:x.stop,tp:x.tp,tgt:x.tgt,
    st:x.status==='closed'?'closed':x.status==='open'?'open':'pend',exit:x.exit,t_out:x.t_out,rn:x.r_mult}]}
}
const RSN={target:'цель',stop:'стоп','trail/BE':'БУ/трейлинг',time:'время'};
function openTrade(x){
  const closed=x.status==='closed';
  openChart({id:x.id,kind:'sk',sh:1,isSK:1,sid:x.id,sym:x.sym,side:x.side,entry:x.entry,stop0:x.stop,stop:x.stop_now||x.stop,tp:x.tp,be:x.be,lock:x.lock,t_in:x.t_in||x.t_sig,
    t_out:closed?x.t_out:null,exit:closed?x.exit:null,net_pct:x.net_pct,r_mult:x.r_mult,reason:RSN[x.reason]||x.reason||'',closed:closed?1:0,ev:x.ev,iv:'30m',sk:skCtx(x)})
}
function openChart(ctx){
  const sv=ctx.closed?{}:loadView(ctx.sym);
  CH=Object.assign({iv:'30m',cs:[],ok:0,loading:0,lim:300},ctx);fitView();
  if(!CH.closed){const cur=px(CH.sym);if(sv.n)CH.view.n=cl(sv.n,12,800)}
  $('#chart').classList.add('on');$('#toast').hidden=true;buildChartHead();reqCandles();dirty()
}
function syncCtx(){
  if(!CH||CH.kind!=='sk')return;const x=(S.items||[]).find(z=>z.id===CH.sid);if(!x)return;
  if(x.status==='closed'&&!CH.closed){Object.assign(CH,{closed:1,t_out:x.t_out,exit:x.exit,net_pct:x.net_pct,r_mult:x.r_mult,reason:RSN[x.reason]||x.reason||'',stop:x.stop_now||x.stop,ev:x.ev,sk:skCtx(x)});CH.cs=[];fitView();buildChartHead();reqCandles();return}
  if(!CH.closed)Object.assign(CH,{entry:x.entry,stop:x.stop_now||x.stop,stop0:x.stop,be:x.be,lock:x.lock,ev:x.ev,t_in:x.t_in||x.t_sig,sk:skCtx(x)})
}
function buildChartHead(){
  const hd=$('#ch_h');hd.replaceChildren();
  const x=h('button','cb','✕');x.onclick=closeChart;hd.append(x,h('b',null,usd(CH.sym).replace('USDT','')),CH.side?side(CH.side):h('span'),CH.id!=null?h('span','mut small','#'+CH.id):h('span'),h('span','sp'));
  for(const iv of Object.keys(IVMS)){const b=h('button','cb'+(CH.iv===iv?' on':''),({'4h':'H4','1d':'D1'})[iv]||iv);b.onclick=()=>{CH.iv=iv;CH.cs=[];CH.cross=null;fitView();buildChartHead();reqCandles();saveSoon()};hd.append(b)}
  const tb=$('#ch_t');tb.replaceChildren();const iv=()=>IVMS[CH.iv];
  const B=[['◀',()=>panTo(leftT()-CH.view.n*iv()*.25)],['▶',()=>panTo(leftT()+CH.view.n*iv()*.25)],['↔−',()=>setN(CH.view.n*1.25,curBase())],['↔+',()=>setN(CH.view.n*.8,curBase())],
    ['↕−',()=>scaleY(1.25)],['↕+',()=>scaleY(1/1.25)],
    ['A',()=>{CH.view.y=null;saveSoon();dirty()}],['⏭',()=>{CH.cross=null;if(CH.closed){const l=CH.lim;fitView();CH.lim=l}else{const v=CH.view;v.follow=true}saveSoon();dirty()}],
    ['⟲',()=>{const l=CH.lim;CH.cross=null;fitView();CH.lim=Math.max(l,CH.lim);if(!CH.closed)CH.view.n=100;saveSoon();dirty()}],['⇄',()=>{INV=!INV;try{localStorage.setItem('inv',INV?'1':'0')}catch(e){}toast('Направление растяжения по шкалам: '+(INV?'инвертировано':'как было'),true)}]];
  for(const [l,f] of B){const b=h('button','cb',l);b.onclick=f;tb.append(b)}
}

/* ---------- страница ---------- */
const FEE_NOW=0.04;
function unr(){let u=0;for(const o of ((S.card&&S.card.open_list)||[])){const cu=px(o.sym);if(cu==null||!o.entry)continue;const s=o.side==='long'?1:-1;u+=o.n*(((cu/o.entry-1)*s*100)-FEE_NOW)/100}return u}
function scLabel(x){return 'SK '+x.sc+' · '+(SCN[x.sc]||'')}
function row(x){
  const r=h('div','ar'),s=x.side==='long'?1:-1,rk=Math.abs(x.entry-x.stop),open=x.status==='open',gate=x.status==='gate',cur=px(x.sym);
  let val=null,lab='';
  if(x.status==='closed'){val=x.r_mult;lab='закрыта · '+(RSN[x.reason]||x.reason||'')}
  else if(open){val=cur!=null&&rk>0?(cur-x.entry)*s/rk:null;lab='идёт'}
  else lab='ждёт входа (лимит)';
  const c1=h('div');c1.style.cssText='display:flex;flex-direction:column;line-height:1.15;min-width:62px';c1.append(h('span','mut small','#'+x.id),h('span','mut small',dts(x.status==='closed'?x.t_out:(x.t_in||x.t_sig))));
  const c2=h('div');c2.style.cssText='display:flex;flex-direction:column;align-items:flex-start;line-height:1.2;flex:1';
  const t=h('div');t.style.cssText='display:flex;gap:6px;align-items:center';t.append(h('b',null,x.sym),side(x.side));
  const sub=h('span','mut small',scLabel(x)+' · '+lab);c2.append(t,sub);
  if(!x.taken&&x.status!=='gate'){const w=h('span','a small',((S.card&&x.t_in&&x.t_in<S.card.t0)?'вне карточки: вошла до старта карточки':'вне карточки: правила (слоты, 1 на монету, не больше 2 в сторону)'));c2.append(w);r.style.opacity='.72'}
  const c3=h('div');c3.style.cssText='display:flex;flex-direction:column;align-items:flex-end;line-height:1.15';
  c3.append(h('b',cls(val),val==null?'—':sg(val,2)+' R'));
  let usdv=null;if(x.status==='closed'&&x.usd!=null)usdv=x.usd;else if(open&&x.taken&&x.n&&cur!=null)usdv=x.n*(((cur/x.entry-1)*s*100)-FEE_NOW)/100;
  if(usdv!=null)c3.append(h('span','small '+cls(usdv),sg(usdv,3)+' $'));
  r.append(c1,c2,c3);r.onclick=()=>openTrade(x);return r
}
let closedN=40;
function render(){
  const C=S.card,ok=Date.now()-S.t<15000;$('#dot').className='dot'+(ok?' ok':'');$('#conn').textContent=ok?'онлайн':'нет связи';
  $('#upd').textContent=S.t?('обновлено '+tm(S.t)):'';
  if(!C){$('#acc').replaceChildren(h('div','mut','Карточка ещё не посчитана: движок собирает данные'));return}
  const U=unr(),bal=C.bal+U,pn=C.pnl+U,wr=C.closed?Math.round(C.wins/C.closed*100):null;
  const ac=$('#acc');ac.replaceChildren();
  for(const [l,v,cl] of [['баланс',bal.toFixed(3)+' $'],['итог',sg(pn,3)+' $',cls(pn)],['старт',C.start.toFixed(2)+' $'],['закрыто',C.closed+(wr!=null?' · Win '+wr+'%':'')],['R',sg(C.r+U*0,2)],['открыто',String(C.open)],['пропущено правилами',String(C.skipped)],['слотов',String(C.slots)],['сигналов',String(C.signals||0)]]){
    const d=h('div');d.append(h('span','mut small',l),h('b',cl||'',v));ac.append(d)}
  $('#rules').textContent='Правила карточки: ставка минимум биржи (ставка '+C.stake+' $ если монеты нет на фьючерсах), плечо '+C.lev+', риск до '+C.rcap+'% баланса, 1 на монету, не больше '+C.max_side+' в сторону; без '+(C.skip_syms||[]).join(', ')+'. Комиссии как у бумажных счетов 18111.';
  const it=S.items||[],op=it.filter(x=>x.status==='open'),gt=it.filter(x=>x.status==='gate'),cl_=it.filter(x=>x.status==='closed');
  const mk=(id,arr,lim)=>{const el=$(id);el.replaceChildren();if(!arr.length){el.append(h('div','card mut','Пока нет'));return}arr.slice(0,lim||999).forEach(x=>el.append(row(x)));if(lim&&arr.length>lim){const b=h('button','cb','ещё '+(arr.length-lim));b.style.margin='8px 0';b.onclick=()=>{closedN+=40;dirty()};el.append(b)}};
  mk('#open',op);mk('#pend',gt);mk('#closed',cl_,closedN);
  $('#nopen').textContent='('+op.length+')';$('#npend').textContent='('+gt.length+')';$('#nclosed').textContent='('+cl_.length+')';
  const eng=S.eng?Math.round((Date.now()+S.off-S.eng)/60000):null;$('#eng').textContent=eng==null?'':('движок: данные обновлены '+eng+' мин назад');
}
addEventListener('resize',dirty);
"""

page = head + "<title>SK · Binance 30m</title>\n" + style + """
</head><body>
<div class="top"><div class="row"><span class="dot" id="dot"></span><span id="conn" class="small mut">подключение…</span><span class="sp"></span><span id="upd" class="small mut"></span></div>
<div class="row" style="margin-top:4px"><span class="big">SK · Binance · 30m</span><span class="sp"></span><span class="small mut" id="eng"></span></div></div>
<div id="msg">Подключение…</div>
<div id="main" hidden>
<h2>Счёт (виртуальный, старт 25 $)</h2><div class="card grid" id="acc"></div><div class="small mut" id="rules" style="margin:0 2px 8px"></div>
<h2>Открытые <span id="nopen"></span></h2><div id="open"></div>
<h2>Ждут входа <span id="npend"></span></h2><div id="pend"></div>
<h2>Закрытые <span id="nclosed"></span></h2><div id="closed"></div>
</div>
<div id="chart"><div class="row" id="ch_h"></div><canvas id="cv"></canvas><div class="row" id="ch_t"></div><div class="small mut" id="ch_f" style="padding-top:4px"></div><div id="toast" hidden></div></div>
<script>
let CH=null,rid=0;const P=new Map();let G=null;
""" + util + "\n" + chart1.replace("let CH=null,rid=0;const P=new Map();let G=null;", "") + "\n" + chart2 + "\n" + chart3 + "\n" + chart4 + "\n" + chart5 + "\n" + chart6 + "\n" + draw + "\n" + mine + "\n</script>\n</body></html>\n"

open(sys.argv[2], "w", encoding="utf-8").write(page)
print("ok", len(page))
