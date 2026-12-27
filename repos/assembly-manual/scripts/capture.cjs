// Finalize an authored preview on a rendering workstation. No remote assets.
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

async function finish(source, output) {
  if (!source || !output?.endsWith('.html') || fs.existsSync(output))
    throw Error('capture.cjs preview.html new-output.html');
  const pdf = output.slice(0,-5)+'.pdf';
  if(fs.existsSync(pdf)) throw Error('PDF target exists');
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || undefined,
    args:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
  try {
    const page = await browser.newPage({offline:true,viewport:{width:1280,height:900}});
    await page.goto(pathToFileURL(path.resolve(source)).href);
    const frames = await page.evaluate(async()=>{
      await document.fonts.ready;
      if(!document.getElementById('am-proof'))throw Error('缺少预览标志');
      const artist=createIllustrator(THREE,manualData[4]);
      const images={};
      manualData[3].forEach((spec,index)=>{
        if(!spec)return;
        const initial=artist.setup(spec);
        function capture(t){
          const camera=spec.paired?{zoom:1.12}:{};
          const canvas=artist.draw({...initial,...camera,t},spec.thumb?640:1440,spec.thumb?320:spec.paired?865:720);
          return canvas.toDataURL('image/jpeg',.94);
        }
        const start=spec.sequential?1/initial.count:0;
        images[index]=capture(spec.paired?start:spec.printPose??initial.t);
        if(spec.paired)images[index+'-end']=capture(1);
      });
      return images;
    });
    // Preserve pristine markup, not the DOM mutated by navigation and saved progress.
    let html=fs.readFileSync(source,'utf8').replace(/<p id="am-proof">[^<]*<\/p>/,'');
    Object.entries(frames).forEach(([i,src])=>{
      if(!src)return;
      const marker=`<img data-frame="${i}"`;
      if(!html.includes(marker)||src.length<4000)throw Error(`检查第 ${i} 帧`);
      html=html.replace(marker,`${marker} src="${src}"`);
    });
    const paper=await browser.newPage({offline:true,javaScriptEnabled:false});
    await paper.setContent(html);
    await paper.evaluate(()=>Promise.all([...document.images].map(img=>img.decode())));
    const bytes=await paper.pdf({preferCSSPageSize:true,printBackground:true,displayHeaderFooter:false});
    fs.writeFileSync(output,html,{flag:'wx'});
    fs.writeFileSync(pdf,bytes,{flag:'wx'});
    console.log(`${Object.keys(frames).length} stills, ${output}, ${pdf}`);
  } finally {await browser.close()}
}
finish(...process.argv.slice(2)).catch(e=>{console.error(e);process.exitCode=1});
