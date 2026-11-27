import sys, pcbnew
b=pcbnew.LoadBoard(sys.argv[1])
def net(ref,pad): return b.FindFootprintByReference(ref).FindPadByNumber(str(pad)).GetNetname()
def rnets(r): return {p.GetNetname() for p in b.FindFootprintByReference(r).Pads()}
ok=True; n=0
def chk(desc,cond):
    global ok,n; cond=bool(cond); n+=1; ok=ok and cond
    if not cond: print("FAIL",desc)
for sig,pin,r,u,jp in (("RA+",11,"R1","U1",3),("RA-",13,"R2","U2",6),("DEC+",15,"R3","U3",4),("DEC-",29,"R4","U4",5)):
    gp=net("J1",pin); an=net(u,1)
    chk(f"{sig} anode", rnets(r)=={gp,an} and gp!=an and gp and an)
    chk(f"{sig} cathode", net(u,2)=="GND")
    chk(f"{sig} collector->jack {jp}", net(u,4)==net("J2",jp) and net(u,4)!="")
    chk(f"{sig} emitter->common", net(u,3)==net("J2",2)=="/ST4_COMMON")
chk("jack pin 1 unused", net("J2",1)=="")
chk("common isolated", net("J2",2)!="GND")
for i,p in ((1,16),(2,18),(3,22),(4,32)): chk(f"IN{i}", net("J3",i)==net("J1",p)!="")
chk("5V", net("J3",5)==net("J1",2)=="+5V"); chk("GND", net("J3",6)=="GND" and net("J1",25)=="GND")
J1=b.FindFootprintByReference("J1")
chk("Pi pin positions", not [k for k in range(1,41) if abs(pcbnew.ToMM(J1.FindPadByNumber(str(k)).GetPosition().x)-(8.37+((k+1)//2-1)*2.54))>0.01 or abs(pcbnew.ToMM(J1.FindPadByNumber(str(k)).GetPosition().y)-(4.77 if k%2 else 2.23))>0.01])
print(n,"checks:", "ALL OK" if ok else "PROBLEMS")
# JLCPCB placement: footprint origins of JLCPCB's (EasyEDA) parts, in KiCad board coordinates
pos=lambda r:(pcbnew.ToMM(b.FindFootprintByReference(r).GetPosition().x), pcbnew.ToMM(b.FindFootprintByReference(r).GetPosition().y))
p1=b.FindFootprintByReference("J2").FindPadByNumber("1").GetPosition()
rows=[]
for r in ("R1","R2","R3","R4"): x,y=pos(r); rows.append((r,x,y,90,"Top"))
for u in ("U1","U2","U3","U4"): x,y=pos(u); rows.append((u,x,y,180,"Top"))
x,y=pos("J1"); rows.append(("J1",x+24.13,y-1.27,0,"Bottom"))       # J1's KiCad origin is pin 1; JLCPCB's is the socket centre
x,y=pos("J3"); rows.append(("J3",x,y+6.35,270,"Top"))               # pin 1 origin -> header centre, pin 1 at the top
rows.append(("J2",pcbnew.ToMM(p1.x)+1.27,pcbnew.ToMM(p1.y)+2.55,90,"Top"))   # EasyEDA origin: 2.55 mm across, 1.27 mm back from pin 1
with open(sys.argv[2],"w",newline="") as f:
    f.write("Designator,Mid X,Mid Y,Rotation,Layer\r\n")
    for r,x,y,rot,l in rows: f.write(f"{r},{x:.2f},{-y:.2f},{rot},{l}\r\n")
