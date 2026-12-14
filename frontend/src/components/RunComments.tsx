"use client";
import { useEffect, useState } from "react";
import { createRunComment, listRunComments, type RunComment } from "@/lib/api";
export default function RunComments({runId}:{runId:string}) {
 const [items,setItems]=useState<RunComment[]>([]),[body,setBody]=useState(""),[error,setError]=useState(""),[busy,setBusy]=useState(false);
 async function refresh(){const result=await listRunComments(runId);setItems(result.comments);}
 useEffect(()=>{setItems([]);void refresh().catch(e=>setError(e instanceof Error?e.message:"Could not load comments"));},[runId]);
 async function submit(e:React.FormEvent){e.preventDefault();setBusy(true);setError("");try{await createRunComment(runId,body);setBody("");await refresh();}catch(e){setError(e instanceof Error?e.message:"Comment failed");}finally{setBusy(false);}}
 return <section className="rounded-xl border border-[#e3eae4] bg-white p-3"><div className="flex items-center justify-between"><p className="text-xs font-semibold text-[#334239]">Team discussion</p><span className="text-[10px] text-[#87938a]">{items.length} comments</span></div>
 <div className="mt-3 max-h-52 space-y-3 overflow-y-auto">{items.length===0?<p className="text-xs text-[#87938a]">No comments yet. Share an observation with your team.</p>:items.map(item=><article key={item.id} className="border-l-2 border-[#cbdccd] pl-3"><div className="flex flex-wrap items-center gap-2"><span className="text-xs font-semibold text-[#35443a]">{item.author}</span><time className="text-[10px] text-[#89958c]">{new Date(item.created_at).toLocaleString()}</time></div><p className="mt-1 whitespace-pre-wrap break-words text-xs leading-relaxed text-[#58665d]">{item.body}</p></article>)}</div>
 <form onSubmit={submit} className="mt-3 space-y-2"><textarea value={body} onChange={e=>setBody(e.target.value)} maxLength={4000} rows={2} placeholder="Add a note for your teammates…" className="w-full resize-y rounded-lg border border-[#dce5dd] px-3 py-2 text-xs text-[#26352b]"/><div className="flex items-center justify-between"><span className="text-[10px] text-[#87938a]">Visible to workspace members</span><button disabled={busy||!body.trim()} className="rounded-lg bg-[#287747] px-3 py-2 text-xs font-semibold text-white disabled:opacity-40">Post comment</button></div></form>{error&&<p role="alert" className="mt-2 text-xs text-red-600">{error}</p>}</section>;
}
