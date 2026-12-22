import {test} from 'node:test';
import assert from 'node:assert/strict';
import {shelfRows,frontPage,displayTitle} from '../reading/web/routes.js';
import {titlePage,translationParts,englishText} from '../reading/web/parallel.js';

test('default shelf and home distinguish a real copy from a listing and archive',()=>{
  const ready={id:'a',title:'本地',ready:true,suggestible:true,kind:'book'};
  const old={...ready,id:'b',title:'旧书',archive:'旧资料',position:{percent:14}};
  const wanted={id:'c',title:'Little Women',shortTitle:'小妇人',ready:false,edition:true,kind:'book',want:true};
  const hidden={...ready,title:'不常推荐',id:'d',feedback:'没兴趣'};
  const tabs=shelfRows([old,ready,wanted,hidden]);
  assert.deepEqual(tabs.get('未读'),[ready,hidden]);
  assert.deepEqual(tabs.get('想读'),[wanted]);
  assert.deepEqual(tabs.get('旧资料'),[old]);
  assert.equal(tabs.has('不感兴趣'),false);
  const reset={...old,kind:'article',position:null,touched:1};
  assert.deepEqual(shelfRows([reset]).get('未读'),[reset]);
  assert.deepEqual(tabs.get('在读'),[old]);
  const last={...ready,kind:'comic',position:{percent:100}};
  assert.deepEqual(shelfRows([last]).get('在读'),[last]);
  last.finished=true;
  assert.deepEqual(shelfRows([last]).get('在读'),[]);
  assert.deepEqual(shelfRows([last]).get('读完'),[last]);
  assert.deepEqual(frontPage([old],[ready],0,4,[wanted,hidden]).books,[ready,wanted]);
  assert.equal(displayTitle(wanted),'小妇人')
});

test('full translation uses the same 1500-scalar first segment as iPhone',()=>{
  const paragraph='A'.repeat(1497)+'🙂\n\n';
  const text=paragraph+'One more paragraph.';
  assert.deepEqual(translationParts(text).map(p=>p.source),[paragraph,'One more paragraph.']);
  assert.equal(translationParts('a'.repeat(1050)).length,1)
});

test('full translation retains Unicode text, including whitespace and paragraph breaks',()=>{
  const text='“Although it was 🌧️ raining, the library was full.”\n\n'.repeat(89)+'🙂'+'a'.repeat(3600);
  const parts=translationParts(text);
  assert.ok(parts.length>=5);
  assert.equal(parts.map(x=>x.source).join(''),text);
  assert.equal(parts[0].start,0);
  for(const x of parts){
    assert.ok(x.end-x.start<=1600);
    assert.equal(Array.from(text).slice(x.start,x.end).join(''),x.source);
    assert.equal(text.slice(x.offset,x.offset+x.source.length),x.source)
  }
  assert.ok(englishText(text));
  assert.ok(!englishText('这是一篇长长的中文文章，里面有个英文名字叫 Little Women。'));
  assert.ok(titlePage('第一卷\n\n某某著','某某','封面'));
  assert.ok(!titlePage('到家时，母亲正在厨房做饭。','家','第一章'))
});

test('continue excludes a hidden card and a precise end without changing shelf history',async()=>{
  const {resumeRows}=await import('../reading/web/routes.js');
  const row={ready:true,kind:'book',position:{percent:20},id:'a',feedback:'没兴趣'};
  const all=[row,{...row,id:'b',resumeHidden:true},{...row,id:'c',position:{percent:100}},
    {...row,id:'d',finished:true},{...row,id:'e',position:{percent:99.99}}];
  assert.deepEqual(resumeRows(all).map(x=>x.id),['a','e']);
  assert.deepEqual(shelfRows(all).get('在读').map(x=>x.id),['a','b','c','e']);
  assert.deepEqual(shelfRows(all).get('读完').map(x=>x.id),['d'])
});
