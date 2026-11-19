// Local HTML design verification. No outside requests and no user browser profile.
const fs=require('fs'),path=require('path');
const root=path.resolve(__dirname,'..'),job=path.resolve(process.argv[2]);
// Browser cache is explicitly configured by the portable launcher.
// Use the already-tested browser/client pair from Baoyu's pinned lockfile.
// The root Playwright version expects a different browser revision.
const runtime=path.resolve(process.env.ACADEMIC_PPT_RUNTIME||path.join(root,'.runtime'));
const {chromium}=require(path.join(runtime,'node/node_modules/playwright'));
async function main(){
  const spec=JSON.parse(fs.readFileSync(path.join(job,'D/deck-spec.json'),'utf8'));
  const scriptTag='<script src="deck-stage.js"></script>';
  const source=fs.readFileSync(path.join(job,'D/deck.html'),'utf8');
  if(!source.includes(scriptTag))throw new Error('Expected the local deck-stage component');
  let browser;
  const report={engine:'Chromium DOM preflight',issues:[],slides:[],externalRequests:[],limits:'HTML preflight does not replace inspection of PowerPoint-rendered images.'};
  try{
    browser=await chromium.launch({headless:true});
    const context=await browser.newContext({viewport:{width:spec.theme.previewWidth,height:spec.theme.previewHeight}});
    await context.route('**/*',route=>{const u=route.request().url();if(u.startsWith('data:'))return route.continue();report.externalRequests.push(u);return route.abort()});
    const page=await context.newPage();
    page.on('pageerror',e=>report.issues.push({code:'browser-error',message:e.message}));
    // The exported design embeds its media. Load the known component from
    // disk to avoid a loopback listener and keep this check fully offline.
    await page.setContent(source.replace(scriptTag,''),{waitUntil:'load'});
    await page.addScriptTag({path:path.join(job,'D/deck-stage.js')});
    await page.evaluate(()=>document.fonts.ready);
    await page.evaluate(()=>document.querySelector('deck-stage').shadowRoot.querySelectorAll('.overlay,.rail,.tap-zone').forEach(n=>n.style.display='none'));
    fs.mkdirSync(path.join(job,'D/preview'),{recursive:true});
    for(let i=0;i<spec.slides.length;i++){
      await page.evaluate(n=>document.querySelector('deck-stage').goTo(n),i);
      await page.waitForTimeout(100);
      const item=await page.evaluate(({id, capacity, strict})=>{
        const slide=document.querySelector(`[data-slide-id="${id}"]`);
        function measure(el, isStrict) {
          const range=document.createRange();
          range.selectNodeContents(el);
          const rects=[...range.getClientRects()].filter(r=>r.width>0 && r.height>0);
          const rows=[];
          for (const r of rects) if (!rows.some(y=>Math.abs(y-r.top)<2)) rows.push(r.top);
          const metrics={lineCount:rows.length};
          if (rects.length) metrics.inkHeight=Math.max(...rects.map(r=>r.bottom))-Math.min(...rects.map(r=>r.top));
          if (isStrict) {
            const probe=el.cloneNode(true);
            Object.assign(probe.style,{position:'fixed',top:'-10000px',left:'0px',height:'auto',
                  width:'max-content',display:'block',whiteSpace:'pre'});
            slide.appendChild(probe);
            metrics.naturalWidth=probe.getBoundingClientRect().width;
            probe.remove();
          }
          return metrics;
        }
        return {id,objects:[...slide.querySelectorAll('[data-object]')].map(el=>({id:el.dataset.object,kind:el.dataset.kind,
          computedColor:getComputedStyle(el).color,computedFontSize:parseFloat(getComputedStyle(el).fontSize),
          overflow:el.dataset.kind==='text'&&(el.scrollWidth>el.clientWidth+2||el.scrollHeight>el.clientHeight+2),
          text:el.textContent,scrollWidth:el.scrollWidth,width:el.clientWidth,scrollHeight:el.scrollHeight,height:el.clientHeight,
          ...(capacity && el.dataset.kind==='text' ? {capacityMetrics:measure(el,strict.includes(el.dataset.object))} : {})}))};
      },{id:spec.slides[i].id,capacity:!!spec.layoutCapacity,strict:spec.layoutCapacity?.singleLine[spec.slides[i].id]||[]});
      for(const o of item.objects){
        if(o.overflow) report.issues.push({code:'text-overflow',slideId:item.id,objectId:o.id,...o});
        else if(spec.layoutCapacity?.singleLine[item.id]?.includes(o.id) && o.capacityMetrics.lineCount>1)
          report.issues.push({code:'capacity-line-wrap',slideId:item.id,objectId:o.id,...o});
      }
      if(spec.workflowContract==='generalized-editorial-v1')for(const o of item.objects.filter(o=>o.kind==='text')){
        const target=spec.slides[i].objects.find(t=>t.id===o.id),ratio=1920/spec.theme.slideWidthInches;
        const rgb=target.color.match(/../g).map(c=>parseInt(c,16)),expectedColor=`rgb(${rgb.join(', ')})`;
        if(o.computedColor!==expectedColor||Math.abs(o.computedFontSize-target.fontSize*ratio/72)>.1)
          report.issues.push({code:'text-style-mismatch',slideId:item.id,objectId:o.id,expectedColor,...o});
      }
      report.slides.push(item);
      await page.locator('deck-stage > section').nth(i).screenshot({path:path.join(job,'D/preview',`slide-${String(i+1).padStart(2,'0')}.png`)});
    }
    if(process.argv.includes('--probe-baoyu'))throw new Error('Optional Baoyu exporter is not bundled; production PptxGenJS remains available.');
  }finally{if(browser)await browser.close()}
  fs.writeFileSync(path.join(job,'D/browser-report.json'),JSON.stringify(report,null,2));
}
main().catch(e=>{console.error(e);process.exitCode=1});
