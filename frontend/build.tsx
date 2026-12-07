import fs from "node:fs"
import path from "node:path"
import React from "react"
import { renderToStaticMarkup } from "react-dom/server"
import parse, { domToReact, attributesToProps, Element, type HTMLReactParserOptions } from "html-react-parser"
import * as Icons from "lucide-react"
import { Button } from "./components/ui/button"
import { Card } from "./components/ui/card"
import { Badge } from "./components/ui/badge"
import { Input } from "./components/ui/input"
import { Textarea } from "./components/ui/textarea"
import { NativeSelect } from "./components/ui/native-select"
import { Label } from "./components/ui/label"
const options:HTMLReactParserOptions = {
 replace(node) {
   if (!(node instanceof Element)) return
   const a=node.attribs,p:any=attributesToProps(a),kids=()=>domToReact(node.children as any,options),cls=a.class||""
   if(a["data-icon"]){const Icon=(Icons as any)[a["data-icon"]]; if(Icon)return <Icon className={cls||undefined} aria-hidden="true" strokeWidth={1.7}/>}
   if(node.name==="button")return <Button {...p} variant={cls.includes("primary")?"default":"ghost"}>{kids()}</Button>
   if((node.name==="section"||node.name==="article")&&/\b(panel|card)\b/.test(cls))return <Card {...p}>{kids()}</Card>
   if(node.name==="span"&&/\bpill\b/.test(cls))return <Badge {...p} variant="outline">{kids()}</Badge>
   if(node.name==="input"&& !["checkbox","hidden"].includes(a.type)) {
      if("value" in p){p.defaultValue=p.value;delete p.value}
      return <Input {...p}/>
   }
   if(node.name==="input"){
      if("checked" in p){p.defaultChecked=p.checked;delete p.checked}
      if("value" in p){p.defaultValue=p.value;delete p.value}
      return <input {...p}/>
   }
   if(node.name==="textarea")return <Textarea {...p} defaultValue={node.children.map((c:any)=>c.data||"").join("")}/>
   if(node.name==="select")return <NativeSelect {...p}>{kids()}</NativeSelect>
   if(node.name==="label"&&p.htmlFor&&!cls.includes("switch-copy"))return <Label {...p}>{kids()}</Label>
 }
}
const shell=renderToStaticMarkup(<>{parse(fs.readFileSync("shell.html","utf8"),options)}</>)
// Inline artwork so AstrBot's sandboxed Plugin View needs no extra asset requests.
const images = { "airi-portrait":"airi-hero.webp", "airi-chibis":"airi-chibi-sheet.webp", "airi-daily":"airi-daily-sheet.webp", ...Object.fromEntries(["overview","chat","moderation","requests","poke","qzone"].map(name=>["airi-header-"+name,"airi-header-"+name+".webp"])) }
const artwork=Object.entries(images).map(([key,file])=>`--${key}:url("data:image/webp;base64,${fs.readFileSync(path.join("assets",file)).toString("base64")}")`).join(";")
const css=':root{'+artwork+'}'+fs.readFileSync("tailwind.out.css","utf8").replaceAll("</style","<\\/style")+fs.readFileSync("glass.css","utf8")
const logic=fs.readFileSync("controller.js","utf8")+fs.readFileSync("extras.js","utf8")
const doc=(sdk:string)=>'<!doctype html>\n<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark"><title>Airi 控制中心</title><style>'+css+'</style></head><body>'+shell+sdk+'<script>'+logic+'</script></body></html>'
fs.mkdirSync("dist",{recursive:true})
fs.writeFileSync("dist/index.html",doc('<script src="/api/plugin/page/bridge-sdk.js"></script>'))
// Standalone, offline preview uses only in-memory fixtures, not the live Bot.
const mock=fs.readFileSync("preview-fixture.js","utf8")
fs.writeFileSync("dist/preview.html",doc('<script>'+mock+'</script>'))
