const fs=require('fs');const s=fs.readFileSync(process.argv[2],'utf8').split('\n');
const a=s.findIndex(l=>/const allMenuGroups = \[/.test(l));let b=a;while(!/^  \]/.test(s[b]))b++;
let src=s.slice(a,b+1).join('\n').replace('const allMenuGroups =','return').replace(/icon: *\w+,? */g,'').replace(/ as any/g,'');
const G=new Function('canView','canViewAny','approvalsActive','bolehHarga','isAdmin','isSuperAdmin',src)(()=>true,m=>m,true,true,true,true);
const o=[];function w(g,show,p,x,inh){const perm=x.permission||inh;const kids=x.children||x.subChildren;
 const f=['pemilikOnly','superAdminOnly','adminOnly','butuhHarga'].filter(k=>x[k]);
 if(kids)kids.forEach(k=>w(g,show,[...p,x.name],k,{perms:[...(inh.perms),...(x.permission?[x.permission]:[])],flags:[...inh.flags,...f]}));
 else o.push({g,show,path:p,name:x.name,desc:x.description||'',href:x.href,perms:[...inh.perms,...(x.permission?[x.permission]:[])],flags:[...inh.flags,...f]});}
G.forEach(g=>g.items.forEach(i=>w(g.groupName,g.show===undefined?null:g.show,[],i,{perms:[],flags:[]})));
fs.writeFileSync(process.argv[3],JSON.stringify(o,null,1));o.forEach(x=>console.log([x.g,x.path.join('>'),x.name,x.href,x.perms.join('+'),x.flags].join(' | ')));console.log(o.length)
