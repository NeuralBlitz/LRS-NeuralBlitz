'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const test=require('node:test');
const vm=require('node:vm');
const ts=require('typescript');
const code=fs.readFileSync(path.join(__dirname,'../src/providers/nbclDocumentSymbolProvider.ts'),'utf8');
const compiled=ts.transpileModule(code,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020},reportDiagnostics:true});
assert.equal((compiled.diagnostics||[]).filter(d=>d.category===ts.DiagnosticCategory.Error).length,0);
const exportsObject={};
class Range{constructor(a,b,c,d){if(typeof a==='object'){this.start=a;this.end=b;}else{this.start={line:a,character:b};this.end={line:c,character:d};}}}
const vscode={Range,SymbolKind:{File:1,Namespace:2,Function:3,Method:4},DocumentSymbol:class{constructor(name,detail,kind,range,selectionRange){Object.assign(this,{name,detail,kind,range,selectionRange,children:[]});}}};
vm.runInNewContext(compiled.outputText,{exports:exportsObject,require(name){if(name==='vscode')return vscode;throw Error('Unexpected import '+name);}});
test('symbol selections preserve indentation and complete dotted command names',()=>{
const provider=new exportsObject.NBCLDocumentSymbolProvider();
const text='# comment\n  /aqm.recursion.fold\n    /apply Causa/Example\n/status-bad\n/export --text="/apply Causa/Fake"';
const document={getText:()=>text,lineCount:5,fileName:'fixture.nbcl'};
const result=provider.provideDocumentSymbols(document,{isCancellationRequested:false});
const sections=result[0].children;
const all=sections.flatMap(s=>s.children);
const dotted=all.find(s=>s.name==='aqm.recursion.fold');
assert.equal(dotted.selectionRange.start.character,2);
assert.equal(dotted.selectionRange.end.character,21);
assert.equal(all.find(s=>s.name==='Causa/Example').selectionRange.start.character,4);
assert.ok(!all.some(s=>s.name==='Causa/Fake'||s.name==='status'));
for(const section of sections)assert.ok(section.selectionRange.start.line>=section.range.start.line);
assert.equal(provider.provideDocumentSymbols(document,{isCancellationRequested:true}).length,0);
});
