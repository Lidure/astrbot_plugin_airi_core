(() => {
 const tabs=[...document.querySelectorAll("[data-poke-tab]")];
 const pages=[...document.querySelectorAll("[data-poke-page]")];
 for(const button of tabs){
   const active=button.dataset.pokeTab==="rules";
   button.setAttribute("aria-pressed", String(active));
   button.addEventListener("click",()=>{
     for(const tab of tabs){const on=tab===button;tab.classList.toggle("selected",on);tab.setAttribute("aria-pressed",String(on));}
     for(const page of pages)page.hidden=page.dataset.pokePage!==button.dataset.pokeTab;
   });
 }
 const target=document.getElementById("breadcrumb-current");
 const update=()=>{
   const nav=document.querySelector("[data-view].active");
   if(nav)target.textContent=nav.querySelector("span")?.textContent||"总览";
 };
 new MutationObserver(update).observe(document.getElementById("page-title"),{childList:true,characterData:true,subtree:true});
 update();
 // Sidebar is independent of the bridge and the active settings draft.
 const app=document.querySelector(".app");
 const toggle=document.getElementById("sidebar-toggle");
 let collapsed=false;
 function setSidebar(next){
   collapsed=!!next;
   app.classList.toggle("sidebar-collapsed",collapsed);
   toggle.setAttribute("aria-expanded",String(!collapsed));
   const label=collapsed?"展开导航栏":"收起导航栏";
   toggle.setAttribute("aria-label",label);
   toggle.title=label;
 }
 toggle.addEventListener("click",()=>setSidebar(!collapsed));
 setSidebar(false);
})();
