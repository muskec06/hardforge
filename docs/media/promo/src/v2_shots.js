// Camera scenes over real Studio screenshots (1920x1080 logical coordinates).
const SHOTS = [
 {id:'s_load', imgs:[{src:'st_empty.png'},{src:'st_load.png',t0:2.6}],
  cam:[[0,0,0,1920],[1.2,0,0,1920],[2.4,0,60,1100],[4.2,0,60,1100],[5.6,0,0,1920]],
  cur:[[0.6,900,700],[2.0,165,208,1],[3.6,165,208],[4.4,1200,900]],
  hl:[{t0:6.2,r:[1582,70,330,62],label:'86 parts · 54 nets',pos:'left'},{t0:7.6,r:[140,14,160,26],label:'Design v1 · versioned'}]},
 {id:'s_sch', imgs:[{src:'st_load.png'}],
  cam:[[0,0,0,1920],[2.0,300,48,1280],[5.5,820,60,640],[8.4,820,60,640]],
  hl:[{t0:2.4,t1:5.2,r:[1500,605,70,24],label:'Compiled in 340 ms',pos:'left'},{t0:5.8,r:[975,82,250,240],label:'STM32G431 · real KiCad symbol',pos:'left'}]},
 {id:'s_graph', imgs:[{src:'st_load.png'}],
  cam:[[0,300,350,1280],[2.0,300,640,1280],[10.9,330,650,1150]],
  hl:[{t0:2.6,t1:6.6,r:[866,712,152,44],label:'Verified block: STM32G431 minimal system'},{t0:6.8,r:[1212,652,302,36],label:'Add block · Library · YAML',pos:'left'}]},
 {id:'s_review', imgs:[{src:'st_load.png'}],
  cam:[[0,1000,0,920],[1.5,1240,40,680],[6.5,1240,40,680],[9.0,1240,360,680],[13.6,1240,380,680]],
  hl:[{t0:1.8,t1:4.2,r:[1590,128,330,24],label:'ERC clean',pos:'left'},{t0:4.2,t1:7.4,r:[1590,153,330,140],label:'Pins assigned automatically',pos:'left'},{t0:7.4,t1:9.6,r:[1590,300,330,72],label:'Current budget per rail',pos:'left'},{t0:9.8,r:[1590,436,330,130],label:'Buck feedback: 43.2 kΩ → 3.31 V',pos:'left'}]},
 {id:'s_lib', imgs:[{src:'st_load.png'},{src:'st_lib.png',t0:1.0}],
  cam:[[0,0,0,1920],[1.6,0,0,1920],[3.6,150,1140/1,1]] ,
  cur:[[0.2,1300,800],[0.9,1473,666,1],[1.6,1600,900]],
  hl:[{t0:2.2,r:[163,1158/1.2,200,30],label:'48 verified blocks'}]}
];
SHOTS[4].cam=[[0,0,0,1920],[1.6,0,0,1920],[3.6,120,40,1200],[8.8,120,200,1200]];
SHOTS[4].hl=[{t0:2.4,r:[160,76,225,34],label:'48 verified blocks, grouped by function'}];
SHOTS.push(
 {id:'s_job', imgs:[{src:'pcbtab_gateway.png'},{src:'st_board.png',t0:5.6}],
  cam:[[0,0,0,1920],[1.0,200,60,1100],[5.0,200,60,1100],[6.2,0,0,1920]],
  cur:[[0.4,900,600],[1.6,912,136],[2.6,912,136],[3.6,512,136,1],[4.6,700,400]],
  hl:[{t0:1.8,t1:3.4,r:[836,116,160,40],label:'4 layers · GND plane'},{t0:3.8,t1:5.4,r:[374,114,276,44],label:'Placement + routing + fab + CAD'}]},
 {id:'s_board', imgs:[{src:'st_board.png'}],
  cam:[[0,0,0,1920],[1.2,290,120,1320],[7,300,130,1300]],
  hl:[{t0:1.4,t1:3.6,r:[313,152,702,431],label:'Routed 4-layer board · 0 DRC errors'},{t0:3.6,t1:5.6,r:[1028,543,540,122],label:'Review 50/50 · EMC 11/11',pos:'above'},{t0:5.4,r:[1028,682,540,84],label:'2 connections marked for KiCad',pos:'above'}]},
 {id:'s_down', imgs:[{src:'st_board.png'},{src:'st_down.png',t0:4.4}],
  cam:[[0,300,130,1300],[1.2,700,580,1000],[4.0,700,580,1000],[5.0,1000,563,920],[8.1,1000,563,920]],
  hl:[{t0:1.4,t1:4.2,r:[1032,872,428,40],label:'CAD package: KiCad · STEP · GLB · PDF · ODB++ · IPC-2581',pos:'above'},{t0:5.2,r:[1590,1012,200,48],label:'KiCad · PDF · BOM + CPL',pos:'left'}]},
 {id:'s_quality', imgs:[{src:'st_quality.png'}],
  cam:[[0,0,0,1920],[1.2,380,120,1200],[2.6,380,120,1200],[3.6,380,540,1200],[6.8,380,560,1200]],
  hl:[{t0:1.3,t1:2.9,r:[426,147,1067,446],label:'Every board job, measured'},{t0:3.6,t1:5.2,r:[426,948,1067,34],label:'Datalogger: clean board · 0 open · 0 DRC',pos:'above'},{t0:5.2,r:[426,613,1067,232],label:'Regression bench baseline',pos:'above'}]}
);
