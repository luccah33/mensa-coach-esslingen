import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {decide, energyView, initialDay, berlinDate} from "../app.js";

const fixture = JSON.parse(readFileSync(new URL("./fixtures/excerpt.json", import.meta.url))).items;
const values = (n, basis) => ({basis, values:{energy_kcal:{value:n, unit:"kcal"}}});
const items = fixture.map((s,i) => ({
  id: String(i), name:s.name, category:s.category,
  is_main:["HAUPTGERICHT","VEGANER RENNER"].includes(s.category),
  labels:s.diet ? [{label:s.diet}] : [],
  nutrition:s.kcal === null ? [] : [values(s.kcal,"100g")],
  price:{student_cents:s.cents,basis:s.basis},
  assessment:{status:"insufficient",score:null,reason:"Zu wenige Angaben."}
}));
const mains = items.slice(1,4);
test("Neun Speisen, ein ausdrücklich veganes Hauptgericht bei allen Prioritäten", () => {
  assert.equal(items.length,9);
  for(const priority of ["balanced","calories","price"]){
    const result=decide(items,true,priority);
    assert.equal(result.item.name,"Schupfnudel-Sauerkraut-Pfanne");
    assert.match(result.reason,/einzige ausdrücklich vegane/);
    assert.equal(items.length,9);
  }
});
test("Drei Hauptgerichte nach Preis oder nach Energiedichte", () => {
  assert.deepEqual(decide(items,false,"price").ranking.map(i=>i.price.student_cents),[299,460,550]);
  const calorie=decide(items,false,"calories");
  assert.deepEqual(calorie.ranking.map(i=>i.id),["1","3","2"]);
  assert.match(calorie.reason,/Weniger kcal je 100 g/);
  assert.equal(energyView(items[1]),"99 kcal je 100 g");
  assert.match(energyView(items[0]),/Keine Nährwerte/);
});
test("Alle Portionswerte haben Vorrang vor gemeinsamen 100-g-Werten", () => {
  const changed=mains.map((m,i)=>({...m,nutrition:[...m.nutrition,values(600-i*100,"portion")]}));
  const r=decide(changed,false,"calories");
  assert.equal(r.base,"portion");assert.equal(r.item.id,"3");
});
test("Verschiedene oder fehlende Bezugsgrößen nutzen ausschließlich bekannte Portionspreise", () => {
  const changed = [ {...mains[0],price:{student_cents:null,basis:"portion"},nutrition:[values(80,"portion")]},
                    {...mains[1],nutrition:[]}, {...mains[2],price:{student_cents:1,basis:"100g"}} ];
  for(const p of ["calories","price"]){assert.equal(decide(changed,false,p).item.id,"2");}
  assert.match(decide(changed,false,"calories").reason,/Ersatzkriterium/);
  assert.equal(decide(changed.slice(0,1).concat(changed.slice(2)),false,"calories").item,null);
});
test("Keine Vegan-Kennzeichnung: weder Kategoriename noch vegane Beilage genügt", () => {
  const r=decide(items.map(i=>i.is_main?{...i,labels:[]}:i),true,"balanced");
  assert.equal(r.item,null);assert.equal(r.title,"Heute ist kein veganes Hauptgericht ausgewiesen.");
});
test("Ranggleichheit berücksichtigt bekannte Portionspreise und danach den Plan", () => {
  const equal = mains.map(m=>({...m,nutrition:[values(99,"100g")],assessment:{status:"rated",score:2,reason:"Beleg."}}));
  equal[0].price={student_cents:null,basis:"portion"};equal[1].price.student_cents=440;equal[2].price.student_cents=440;
  for(const p of ["calories","balanced","price"]) assert.equal(decide(equal,false,p).item.id,"2");
});
test("Fehlende Bewertungen werden nicht als schlechter KI-Score gerechnet", () => {
  const unavailable=mains.map(i=>({...i,assessment:{status:"unavailable",score:null}}));
  assert.equal(decide(unavailable,false,"balanced").item,null);
  assert.match(decide(unavailable,false,"balanced").reason,/nicht verfügbar/);
  assert.ok(decide(unavailable,false,"price").item);
});
test("Deutsches Tagesdatum, Wochenende und abgelaufener Plan", () => {
  const days=["2026-11-27","2026-11-30"].map(date=>({date}));
  assert.equal(berlinDate(new Date("2026-11-26T23:30:00Z")),"2026-11-27");
  assert.equal(initialDay(days,"2026-11-27"),days[0]);assert.equal(initialDay(days,"2026-11-28"),days[1]);
  assert.equal(initialDay(days,"2026-12-02"),days[1]);
});
