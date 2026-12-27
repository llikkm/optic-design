using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Web.Script.Serialization;
using ZOSAPI;
using ZOSAPI.Analysis;
using ZOSAPI.Editors;
using ZOSAPI.Editors.MFE;
using ZOSAPI.Tools.Optimization;
using ZOSAPI.Wizards;
using M = ZOSAPI.Editors.MFE.MeritOperandType;

public class Stage {
    public double[] fields;
    public string method;
    public bool fitGlass;
    public double dispersion;
    public double length, back, mtf, edge, focusWeight, geomWeight, mtfWeight, distortion;
    public int cycles, sample;
}
public class Job {
    public Dictionary<string,string> replacements;
    public Stage refit;
    public string strategy, targetAxis;
    public int weakWave;
    public bool quickFocus;
    public bool diagnose;
    public double targetField;
    public bool workbench, curvature, glassThickness, airGap, moveStop, orthogonal;
    public int[] fixedGlass = new int[0];
    public double[] edgeExtra;
    public double[][] glassData;
    public string[] glassNames;
    public string[] inputs;
    public Stage[] stages;
    public double[] fields, audit;
    public int cores, auditSample;
    public double focal, frequency, minGlass, minAir, maxAir=20, maxGlass=12;
}
public class LensWorker {
    static readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly IOpticalSystem sys;
    readonly Job job;
    readonly string root;
    LensWorker(IOpticalSystem system, Job settings, string folder) {
        sys=system; job=settings; root=folder;
    }
    void Load(string path) {
        if (!sys.LoadFile(path,false) || !String.Equals(sys.SystemFile,path,StringComparison.OrdinalIgnoreCase))
            throw new IOException("Cannot load "+path);
        if (sys.LDE.NumberOfSurfaces<4) throw new Exception("Invalid system");
    }
    void Fields(double[] angles) {
        var f=sys.SystemData.Fields;
        while(f.NumberOfFields>angles.Length)
            if(!f.RemoveField(f.NumberOfFields)) throw new Exception("Cannot remove field");
        for(int i=0;i<angles.Length;i++) {
            var r=i<f.NumberOfFields?f.GetField(i+1):f.AddField(0,angles[i],1);
            r.X=0; r.Y=angles[i]; r.Weight=1;
        }
        f.ClearVignetting();
    }
    int Add(M code,double target,double weight,params double[] pars) {
        var row=sys.MFE.AddOperand();
        if(!row.ChangeType(code)) throw new Exception("Operand unavailable: "+code);
        for(int i=0;i<pars.Length;i++) {
            var cell=row.GetOperandCell((MeritColumn)((int)MeritColumn.Param1+i));
            if(cell.DataType==CellDataType.Integer) cell.IntegerValue=checked((int)pars[i]);
            else cell.DoubleValue=pars[i];
        }
        row.Target=target; row.Weight=weight;
        return row.OperandNumber;
    }
    void Configure(Stage s) {
        var lde=sys.LDE;
        int last=lde.NumberOfSurfaces-2;
        var mf=sys.MFE;
        mf.RemoveOperandsAt(1,mf.NumberOfOperands);
        Add(M.EFFL,job.focal,s.focusWeight,0,2);
        Add(M.TOTR,s.length,s.geomWeight);
        Add(M.CTGT,s.back,s.geomWeight,last);
        Add(M.DIMX,s.distortion,1,3,2);
        for(int i=1;i<=last;i++){
            var lens=lde.GetSurfaceAt(i);
            bool air=String.IsNullOrEmpty(lens.Material);
            if(job.workbench) {
                // Source ZMX files can already contain variables or material substitutes.
                lens.RadiusCell.MakeSolveFixed();
                lens.ThicknessCell.MakeSolveFixed();
                if(!air) lens.MaterialCell.MakeSolveFixed();
            }
            if(!lens.IsStop && (!job.workbench || job.curvature)) lens.RadiusCell.MakeSolveVariable();
            bool atStop=lens.IsStop || lde.GetSurfaceAt(i+1).IsStop;
            if(!job.workbench || (air ? (atStop ? job.moveStop : job.airGap) : job.glassThickness))
                lens.ThicknessCell.MakeSolveVariable();
            if(s.fitGlass && job.replacements==null && !air && !job.fixedGlass.Contains(i)){
                string name;
                double nd,vd,dpg;
                if(!lde.GetGlass(i,out name,out nd,out vd,out dpg)) throw new Exception("Missing glass");
                var cell=lens.MaterialCell;
                var spec=cell.CreateSolveType(SolveType.MaterialModel);
                var model=spec._S_MaterialModel;
                model.IndexNd=nd; model.AbbeVd=vd; model.dPgF=dpg;
                model.VaryIndex=true; model.VaryAbbe=s.dispersion>0; model.VarydPgF=false;
                if(cell.SetSolveData(spec)!=SolveStatus.Success) throw new Exception("Glass solve failed");
                Add(M.INDX,nd,0.5,i,2);
                if(s.dispersion>0) {
                    int f=Add(M.INDX,0,0,i,1),c=Add(M.INDX,0,0,i,3);
                    Add(M.DIFF,(nd-1)/vd,s.dispersion,f,c);
                }
            }
            double limit=air?job.minAir:job.minGlass;
            Add(M.CTGT,limit+s.edge,s.geomWeight,i);
            Add(M.CTLT,(air?job.maxAir:job.maxGlass)-s.edge,s.geomWeight,i);
            double extra=job.edgeExtra==null?0:job.edgeExtra[i-1];
            Add(air?M.MNEA:M.MNEG,limit+s.edge+extra,s.geomWeight,i,i);
        }
        if(s.method=="Contrast" || s.method=="Wavefront" || s.method=="Spot") {
            var w=mf.SEQOptimizationWizard2;
            w.Type=OptimizationTypes.RMS;
            w.Criterion=(CriterionTypes)Enum.Parse(typeof(CriterionTypes),s.method);
            w.Reference=ReferenceTypes.Centroid;
            w.SpatialFrequency=job.frequency;
            w.XSWeight=1; w.YTWeight=1;
            w.UseGaussianQuadrature=true; w.Rings=s.sample; w.Arms=PupilArmsCount.Arms_8;
            w.UseGlassBoundaryValues=false; w.UseAirBoundaryValues=false;
            w.IgnoreLateralColor=false; w.UseAllFields=true; w.UseMaximumDistortion=false;
            w.StartAt=mf.NumberOfOperands+1; w.OverallWeight=s.mtfWeight;
            w.Apply();
            return;
        }
        for(int i=1;i<=sys.SystemData.Fields.NumberOfFields;i++){
            foreach(M code in new[]{M.MTFT,M.MTFS}) {
                if(i==1 && code==M.MTFS) continue;
                int op=Add(code,s.mtf,0.05*s.mtfWeight,s.sample,0,i,job.frequency);
                double angle=sys.SystemData.Fields.GetField(i).Y;
                bool hit=job.strategy!=null && angle==job.targetField;
                bool weak=(code==M.MTFT?"T":"S")==job.targetAxis;
                double boost=hit && (weak || job.strategy=="field") ? 2.0 : 1.0;
                Add(M.OPGT,s.mtf,s.mtfWeight*boost,op);
                if(hit && weak && job.strategy=="color") {
                    foreach(int wave in new[]{1,3,job.weakWave}.Distinct()) {
                        int mono=Add(code,0,0,s.sample,wave,i,job.frequency);
                        Add(M.OPGT,s.mtf,s.mtfWeight*(wave==job.weakWave?.65:.35),mono);
                    }
                }
            }
        }
    }
    void SelectGlass() {
        for(int i=1;i<sys.LDE.NumberOfSurfaces-1;i++) {
            var r=sys.LDE.GetSurfaceAt(i);
            if(r.MaterialCell.Solve!=SolveType.MaterialModel) continue;
            var model=r.MaterialCell.GetSolveData()._S_MaterialModel;
            double nd=model.IndexNd,vd=model.AbbeVd;
            int best=Enumerable.Range(0,job.glassNames.Length).OrderBy(k=>{
                var g=job.glassData[k];
                return Math.Pow(g[0]-nd,2)+Math.Pow(7*((g[0]-1)/g[1]-(nd-1)/vd),2);
            }).First();
            Console.WriteLine("Surface {0}: {1:F4}/{2:F2} -> {3}",i,nd,vd,job.glassNames[best]);
            r.MaterialCell.MakeSolveFixed();
            r.Material=job.glassNames[best];
            if(r.Material!=job.glassNames[best]) throw new Exception("Cannot assign catalog glass");
        }
    }
    void Optimize(Stage s) {
        Configure(s);
        double before=sys.MFE.CalculateMeritFunction();
        var opt=sys.Tools.OpenLocalOptimization();
        if(opt==null) throw new Exception("Optimizer unavailable");
        try {
            opt.Algorithm=job.orthogonal?OptimizationAlgorithm.OrthogonalDescent:OptimizationAlgorithm.DampedLeastSquares;
            opt.NumberOfCores=Math.Min(job.cores,opt.MaxCores);
            opt.Cycles=(OptimizationCycles)Enum.Parse(typeof(OptimizationCycles),"Fixed_"+s.cycles+"_Cycle"+(s.cycles==1?"":"s"));
            if(job.workbench) {
                var status=opt.RunAndWaitWithTimeout(job.orthogonal?30:75);
                if(status==ZOSAPI.Tools.RunStatus.TimedOut) {
                    if(opt.CanCancel) opt.Cancel();
                    opt.WaitForCompletion();
                    throw new TimeoutException("Round exceeded time limit. Keep last validated lens.");
                }
                if(status!=ZOSAPI.Tools.RunStatus.Completed) throw new Exception("Optimizer: "+status);
            } else opt.RunAndWaitForCompletion();
            if(!String.IsNullOrEmpty(opt.ErrorMessage)) throw new Exception(opt.ErrorMessage);
            Console.WriteLine("{0} {1:G5} -> {2:G5}",job.orthogonal?"OD":"DLS",before,opt.CurrentMeritFunction);
        } finally {opt.Close();}
        if(s.fitGlass && job.replacements==null) SelectGlass();
    }
    void PrepareTrial() {
        if(job.replacements!=null) {
            foreach(var item in job.replacements) {
                int i=Int32.Parse(item.Key);
                var r=sys.LDE.GetSurfaceAt(i);
                if(!job.stages.Single().fitGlass || job.fixedGlass.Contains(i) ||
                    String.IsNullOrEmpty(r.Material) || !job.glassNames.Contains(item.Value))
                    throw new Exception("Forbidden glass substitution");
                string old=r.Material;
                r.MaterialCell.MakeSolveFixed();
                r.Material=item.Value;
                if(r.Material!=item.Value || r.Material==old) throw new Exception("Glass replacement failed");
                Console.WriteLine("Glass {0}: {1} -> {2}",i,old,r.Material);
            }
        }
        if(job.quickFocus && job.airGap) {
            var last=sys.LDE.GetSurfaceAt(sys.LDE.NumberOfSurfaces-2);
            double old=last.Thickness;
            last.ThicknessCell.MakeSolveFixed();
            var q=sys.Tools.OpenQuickFocus();
            if(q==null) throw new Exception("Quick Focus unavailable");
            try {
                q.Criterion=ZOSAPI.Tools.General.QuickFocusCriterion.SpotSizeRadial;
                q.UseCentroid=true;
                q.RunAndWaitForCompletion();
                if(!String.IsNullOrEmpty(q.ErrorMessage)) throw new Exception(q.ErrorMessage);
            } finally {q.Close();}
            Console.WriteLine("Quick Focus {0:F6} -> {1:F6}",old,last.Thickness);
        }
        if(job.refit!=null) Optimize(job.refit);
    }
    double Read(M op,int a=0,int b=0,double c=0,double d=0){
        return sys.MFE.GetOperandValue(op,a,b,c,d,0,0,0,0);
    }
    void Measure(string tag,double[] angles,int sample){
        Fields(angles);
        var lde=sys.LDE;
        int last=lde.NumberOfSurfaces-2;
        double efl=Read(M.EFFL,0,2),total=Read(M.TOTR),back=lde.GetSurfaceAt(last).Thickness;
        var surfaces=new List<object>();
        for(int i=1;i<=last;i++){
            var r=lde.GetSurfaceAt(i);
            double nd=!String.IsNullOrEmpty(r.Material)?Read(M.INDX,i,2):1;
            surfaces.Add(new {id=i,glass=r.Material,nd=nd,thick=r.Thickness,edge=Read(M.ETVA,i),
                curvature=Double.IsInfinity(r.Radius)||r.Radius==0?0:1/r.Radius,
                semi=r.SemiDiameter,mechanical=r.MechanicalSemiDiameter,stop=r.IsStop});
        }
        var data=new List<object>();
        double worst=1;
        for(int i=1;i<=angles.Length;i++){
            double a=angles[i-1],y=Read(M.REAY,last+1,2,0,a/angles.Last());
            double t=Read(M.MTFT,sample,0,i,job.frequency),s=Read(M.MTFS,sample,0,i,job.frequency);
            worst=Math.Min(worst,Math.Min(t,s));
            data.Add(new {angle=a,t=t,s=s,height=y,distortion=a==0?0:100*(y/(efl*Math.Tan(a*Math.PI/180))-1)});
        }
        var image=lde.GetSurfaceAt(last+1);
        var result=new {tag=tag,efl=efl,total=total,back=back,sample=sample,surfaces=surfaces,fields=data,status=sys.UpdateStatus(),
            image=new {semi=image.SemiDiameter,curvature=Double.IsInfinity(image.Radius)||image.Radius==0?0:1/image.Radius}};
        File.WriteAllText(Path.Combine(root,tag+".json"),json.Serialize(result));
        Console.WriteLine("{0} f={1:F6} L={2:F4} B={3:F4} minMTF={4:F5}",tag,efl,total,back,worst);
    }
    // All focus offsets apply only to this in-memory diagnostic copy.
    void Diagnose() {
        var angles=new double[]{0,21,job.targetField,30}.Distinct().OrderBy(x=>x).ToArray();
        Fields(angles);
        int field=Array.IndexOf(angles,job.targetField)+1;
        int last=sys.LDE.NumberOfSurfaces-2;
        var surface=sys.LDE.GetSurfaceAt(last);
        double original=surface.Thickness;
        var files=new List<string>();
        var warnings=new List<string>();
        foreach(var type in new[]{AnalysisIDM.SeidelCoefficients,AnalysisIDM.FieldCurvatureAndDistortion,
                                  AnalysisIDM.LateralColor,AnalysisIDM.LongitudinalAberration,
                                  AnalysisIDM.RayFan,AnalysisIDM.FocalShiftDiagram}) {
            IA_ report=null;
            try {
                report=sys.Analyses.New_Analysis_SettingsFirst(type);
                report.ApplyAndWaitForCompletion();
                string file=type+".txt";
                if(report.GetResults().GetTextFile(Path.Combine(root,file))) files.Add(file);
                else warnings.Add(type+" export unavailable");
            } catch(Exception e) { warnings.Add(type+": "+e.Message); }
            finally { if(report!=null) report.Close(); }
        }
        var rays=new List<object>();
        foreach(double angle in angles) {
            double hy=angle/30;
            for(int w=1;w<=3;w++) {
                double chief=Read(M.REAY,last+1,w,0,hy);
                var fan=new List<double>();
                for(int k=-4;k<=4;k++)
                    fan.Add(1000*(sys.MFE.GetOperandValue(M.REAY,last+1,w,0,hy,0,k/4.0,0,0)-chief));
                rays.Add(new {angle=angle,wave=w,height=chief,fan=fan});
            }
        }
        var points=new List<object>();
        surface.ThicknessCell.MakeSolveFixed();
        try {
            for(int i=-10;i<=10;i++) {
                surface.Thickness=original+i*.01;
                if(Math.Abs(surface.Thickness-original-i*.01)>1e-8) throw new Exception("Focus offset failed");
                var t=new double[4]; var s=new double[4];
                for(int wave=0;wave<=3;wave++) {
                    t[wave]=Read(M.MTFT,job.auditSample,wave,field,job.frequency);
                    s[wave]=Read(M.MTFS,job.auditSample,wave,field,job.frequency);
                }
                double axis=Read(M.MTFT,job.auditSample,0,1,job.frequency);
                points.Add(new {um=i*10,t=t,s=s,axis=axis});
            }
        } finally { surface.Thickness=original; }
        var result=new {angle=job.targetField,back=original,sample=job.auditSample,frequency=job.frequency,
            warnings=warnings,files=files,points=points,rays=rays,status=sys.UpdateStatus()};
        File.WriteAllText(Path.Combine(root,"diagnosis.json"),json.Serialize(result));
    }
    void Execute(string source) {
        string id=Path.GetFileNameWithoutExtension(source);
        string path=Path.Combine(root,source);
        Load(path);
        if(job.diagnose) {Diagnose();return;}
        if(job.workbench && source.EndsWith(".zos",StringComparison.OrdinalIgnoreCase)) {
            path=Path.ChangeExtension(path,".zmx");
            sys.SaveAs(path);
            Load(path);
        }
        if(!job.workbench || job.stages.Length==0) {
            Measure(id,job.audit,job.auditSample);
            Load(path);
        }
        for(int i=0;i<job.stages.Length;i++) {
            string tag=id+"-s"+(i+1);
            Fields(job.stages[i].fields??job.fields);
            if(job.workbench) PrepareTrial();
            Optimize(job.stages[i]);
            string saved=Path.Combine(root,tag+".zmx");
            sys.SaveAs(saved);
            Load(saved);
            Measure(tag,job.audit,job.auditSample);
            Load(saved);
        }
    }
    // One independent OpticStudio instance per pipe, closed on EOF.
    public static void Serve(string folder) {
        var conn=new ZOSAPI_Connection();
        conn.ConnectionTimeoutSeconds=120;
        var app=conn.CreateNewApplication();
        if(app==null) throw new Exception("No application");
        try {
            if(!app.IsValidLicenseForAPI) throw new Exception("API unavailable: "+app.LicenseStatus);
            Console.WriteLine("@ready");
            string name;
            while((name=Console.ReadLine())!=null) {
                try {
                    string path=Path.Combine(folder,name,"job.json");
                    var settings=json.Deserialize<Job>(File.ReadAllText(path));
                    var worker=new LensWorker(app.PrimarySystem,settings,Path.GetDirectoryName(path));
                    worker.Execute(settings.inputs.Single());
                    Console.WriteLine("@done");
                } catch(TimeoutException ex) {
                    Console.WriteLine(ex.ToString());
                    Console.WriteLine("@timeout");
                } catch(Exception ex) {
                    Console.WriteLine(ex.ToString());
                    Console.WriteLine("@failed");
                }
            }
        } finally {app.CloseApplication();}
    }
    public static void Run(string path) {
        var settings=json.Deserialize<Job>(File.ReadAllText(path));
        var conn=new ZOSAPI_Connection();
        conn.ConnectionTimeoutSeconds=120;
        var app=conn.CreateNewApplication();
        if(app==null) throw new Exception("No application");
        try{
            if(!app.IsValidLicenseForAPI) throw new Exception("API unavailable: "+app.LicenseStatus);
            var worker=new LensWorker(app.PrimarySystem,settings,Path.GetDirectoryName(path));
            foreach(string input in settings.inputs) worker.Execute(input);
        } finally {app.CloseApplication();}
    }
}
