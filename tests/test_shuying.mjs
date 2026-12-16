import test from 'node:test';
import assert from 'node:assert/strict';

test('mounted library keeps all internal links and return paths inside the household origin', async()=>{
  globalThis.location = { pathname:'/cinema/reading/shelf' };
  try{
    const routes=await import('../reading/web/routes.js?mounted');
    assert.equal(routes.readerURL('/shelf'),'/cinema/reading/shelf');
    assert.equal(routes.readerURL('/cinema/reading/shelf?page=2'),'/cinema/reading/shelf?page=2');
    assert.equal(routes.readerURL('/requests'),'/cinema/requests?scope=books');
    assert.equal(routes.returnPath(new URL('https://movie.test/cinema/reading/shelf?page=2&secret=x')),'/shelf?page=2');
    assert.throws(()=>routes.readerURL('//other.invalid'));
    assert.throws(()=>routes.readerURL('https://other.invalid'));
  }finally{delete globalThis.location}
});
