from playwright.sync_api import sync_playwright
import os
from math import comb
from pathlib import Path
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM'))
 p=b.new_page(viewport={'width':1180,'height':1000})
 errors=[]
 p.on('pageerror',lambda e: errors.append(str(e)))
 p.goto(Path(__file__).with_name("Range-Explorer-7-Variantes.html").resolve().as_uri())
 def wait(ok=True):
  p.wait_for_function("!document.getElementById('go').disabled",timeout=12000)
  if ok: assert p.locator('#csv').is_enabled(),p.inner_text('#notice')
  assert 'NaN' not in p.inner_text('body')
 def act(s,ok=True):
  p.click(s);wait(ok)
 def game(i):act('#games button:nth-child(%d)'%(i+1))
 def current():return p.evaluate('latest')
 def edit(board,hand,dead='',ok=True):
  for key,val in [('board',board),('dead',dead),('rng',hand)]:p.fill('#'+key,val)
  act('#go',ok)
 wait()
 for i,n in enumerate([2,2,4,4,5,5,6]):
  game(i)
  a=current()
  print(i,a['legal'],a['blocked'],a['lines'][0])
  if i==3:
   assert a['lines'][0][-1]=='5‑4‑3‑2‑A' and a['lines'][0][2]=='Couleur'
   with p.expect_download() as ev:p.click('#csv')
   assert len(Path(ev.value.path()).read_text().splitlines())==15
  p.fill('#board','JsTs9s')
  act('#all')
  a=current();assert a['legal']==comb(33 if i==1 else 49,n)
  assert sum(v[0] for v in a['bins'])==a['legal']
  if i in (3,5):assert a['lowBins'][0][0]==a['legal']
  if i==2:assert [v[0] for v in a['bins']]==[26460,87268,19710,8616,31587,35084,0,0,3151]
  act('#sample')
 p.click('#all');p.click('#stop');p.wait_for_timeout(300);assert not current()
 act('#sample')
 game(1)
 edit('6s7d9h8cAc','AsAd@100')
 assert current()['lines'][0][2]=='Brelan'
 p.select_option('#sd','straight');wait()
 assert current()['lines'][0][2]=='Quinte'
 edit('6s7d9h','Ac2d@50',ok=False)
 act('#sample')
 game(0);edit('JsTs9s','AKo@50,AKs@100,AA@100');assert current()['legal']==22 and current()['total']==1600
 edit('JsTs9s','AKs@100','As');assert current()['legal']==3
 edit('JsTs9sQsKs','AhAd@100');assert current()['lines'][0][2]=='Quinte flush'
 game(2);act('#six');assert current()['legal']==3 and current()['blocked']==3
 edit('JsTs9s','AA@100,KK@50');assert current()['legal']==12206
 edit('JsTs9s','AsAh@100',ok=False)
 edit('JsTs9s','KcKs9c9s@50',ok=False)
 edit('JsTs9s','KsKd9h9d@0',ok=False)
 edit('JsTs9s','KcKd9c9d@100,KdKc9d9c@50');assert current()['total']==100
 game(5);p.set_viewport_size({'width':365,'height':900})
 assert p.evaluate('document.documentElement.scrollWidth')==365
 assert not errors,errors
 print("OK")
 b.close()
