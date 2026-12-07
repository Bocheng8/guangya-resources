(function(root){
  'use strict';
  const normalize=value=>String(value??'').normalize('NFKC').toLocaleLowerCase().replace(/\s+/g,' ').trim();
  const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function distance(a,b){let row=Array.from({length:b.length+1},(_,i)=>i);for(let i=0;i<a.length;i++){const next=[i+1];for(let j=0;j<b.length;j++)next[j+1]=Math.min(next[j]+1,row[j+1]+1,row[j]+(a[i]===b[j]?0:1));row=next;}return row[b.length];}
  function tokenScore(token,text){if(text.includes(token))return 20;if(token.length<3||token.length>30)return 0;const words=text.match(/[a-z0-9]+|[\u3400-\u9fff]+/g)||[];for(const word of words){if(Math.abs(word.length-token.length)<=1&&distance(token,word)<=1)return 5;}if(token.length>=3&&token.length<=12){for(let i=0;i<=text.length-token.length;i++){if(distance(token,text.slice(i,i+token.length))<=1)return 3;}}return 0;}
  function search(posts,query,category='all',sort='relevance'){
    const tokens=normalize(query).split(' ').filter(Boolean).slice(0,12);
    return posts.filter(p=>category==='all'||p.category===category).map(p=>{const title=normalize(p.title);const text=normalize([p.title,p.summary,...(p.tags||[]),p.body].join(' '));let score=0;for(const token of tokens){const s=tokenScore(token,text);if(!s)return null;score+=s+(title.includes(token)?40:0);}return {post:p,score};}).filter(Boolean).sort((a,b)=>{
      if(sort==='hot')return (b.post.heat||0)-(a.post.heat||0)||b.post.date.localeCompare(a.post.date);
      if(sort==='latest'||!tokens.length)return b.post.date.localeCompare(a.post.date);
      return b.score-a.score||b.post.date.localeCompare(a.post.date);
    }).map(x=>x.post);
  }
  function safeUrl(value,{image=false}={}){if(typeof value!=='string'||!value.trim())return '';const s=value.trim();if(/^(?:assets|media|images)\/[a-zA-Z0-9_./%\-\u3400-\u9fff]+$/.test(s)&&!s.includes('..'))return s;try{const u=new URL(s);if(u.username||u.password)return '';if(image?u.protocol!=='https:':!['https:','http:'].includes(u.protocol))return '';return u.href;}catch{return '';}}
  const api={normalize,escape,search,safeUrl};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.Guangya=api;
})(typeof window==='undefined'?globalThis:window);
