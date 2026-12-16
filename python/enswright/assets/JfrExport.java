import jdk.jfr.consumer.*;
import java.nio.file.*;
import java.io.*;
import java.util.*;

class JfrExport {
    static String json(Object value) {
        if(value==null)return "null";
        if(value instanceof Number || value instanceof Boolean)return value.toString();
        if(value instanceof Map<?,?> map){List<String> out=new ArrayList<>();for(var e:map.entrySet())out.add(json(e.getKey().toString())+":"+json(e.getValue()));return "{"+String.join(",",out)+"}";}
        if(value instanceof List<?> list){List<String> out=new ArrayList<>();for(Object e:list)out.add(json(e));return "["+String.join(",",out)+"]";}
        StringBuilder out=new StringBuilder("\"");for(char c:value.toString().toCharArray()){switch(c){case '"':out.append("\\\"");break;case '\\':out.append("\\\\");break;case '\n':out.append("\\n");break;case '\r':out.append("\\r");break;case '\t':out.append("\\t");break;default:if(c<32)out.append(String.format("\\u%04x",(int)c));else out.append(c);}}return out.append('"').toString();
    }
    public static void main(String[] args)throws Exception {
        int limit=Integer.parseInt(args[2]),scanned=0;
        Set<String> supported=Set.of("jdk.ExecutionSample","jdk.NativeMethodSample","jdk.ObjectAllocationSample","jdk.ObjectAllocationOutsideTLAB","jdk.ObjectAllocationInNewTLAB",
            "jdk.CPULoad","jdk.GCHeapSummary","jdk.GarbageCollection","jdk.GCPhasePause","jdk.JavaMonitorEnter","jdk.JavaMonitorWait","jdk.ThreadPark","jdk.ThreadSleep","jdk.SocketRead","jdk.SocketWrite","jdk.FileRead","jdk.FileWrite");
        try(RecordingFile file=new RecordingFile(Path.of(args[0]));BufferedWriter out=Files.newBufferedWriter(Path.of(args[1]))){
            while(file.hasMoreEvents()){
                RecordedEvent event=file.readEvent();String type=event.getEventType().getName();
                if(++scanned>limit)throw new IOException("JFR scanned-event budget exceeded; no partial success");
                if(!supported.contains(type)&&!type.startsWith("enswright."))continue;
                Map<String,Object> row=new LinkedHashMap<>(),attrs=new LinkedHashMap<>();
                row.put("type",type);row.put("start_ms",event.getStartTime().getEpochSecond()*1000.0+event.getStartTime().getNano()/1000000.0);
                row.put("duration_ms",event.getDuration().toNanos()/1000000.0);
                RecordedThread thread=event.hasField("sampledThread")?event.getThread("sampledThread"):event.getThread();
                row.put("thread",thread==null?"unknown":thread.getJavaName());
                List<Map<String,Object>> frames=new ArrayList<>();RecordedStackTrace stack=event.getStackTrace();
                if(stack!=null){if(stack.getFrames().size()>512)throw new IOException("Stack depth budget exceeded");
                    for(RecordedFrame f:stack.getFrames()){Map<String,Object> frame=new LinkedHashMap<>();RecordedMethod method=f.getMethod();frame.put("class",method==null?"<unresolved>":method.getType().getName());frame.put("method",method==null?"<unresolved>":method.getName());frame.put("descriptor",method==null?"":method.getDescriptor());frame.put("line",f.getLineNumber());if(method==null)attrs.put("unresolvedFrames",true);frames.add(frame);}attrs.put("stackTruncated",stack.isTruncated());Collections.reverse(frames);}
                row.put("stack",frames);
                for(String key:List.of("weight","allocationSize","tlabSize","heapUsed","when","jvmUser","jvmSystem","machineTotal","name","cause","gcId","bytesRead","bytesWritten","address","port","timeout","timedOut","monitorClass","previousOwner","objectClass","cacheName","counter_mode","direction","player","state","hits","misses","entries","operation","owner","region","x","z","bytes","packets","bytesMeasured","world","scope","implementation","outcome","observed","limited","failures")){
                    if(!event.hasField(key))continue;Object value=event.getValue(key);
                    if(value instanceof RecordedClass c)value=c.getName();else if(value instanceof RecordedThread t)value=t.getJavaName();
                    if(value==null || value instanceof Number || value instanceof Boolean || value instanceof String)attrs.put(key,value);
                }
                row.put("attrs",attrs);out.write(json(row));out.newLine();
            }
        }
    }
}
