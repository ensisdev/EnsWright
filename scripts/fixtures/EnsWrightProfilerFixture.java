import jdk.jfr.*;
import java.nio.file.*;
import java.time.Duration;

class EnsWrightProfilerFixture {
    @Name("enswright.database.query") static class Database extends Event {String operation="fixture.find";String owner="EnsWrightFixture";}
    @Name("enswright.cache") static class Cache extends Event {String cacheName="menu";String counter_mode="delta";long hits=3,misses=1,entries=5;}
    @Name("enswright.packet") static class Packet extends Event {String direction="outbound",player="FixturePlayer";long bytes=128;}
    @Name("enswright.region.tick") static class Region extends Event {String region="fixture-region";int x=10,z=20;}
    static volatile double result;
    static void busy(){long end=System.nanoTime()+300_000_000L;double sum=0;while(System.nanoTime()<end){for(int i=1;i<20000;i++)sum+=Math.sin(i);}result=sum;}
    public static void main(String[] args)throws Exception{
        try(Recording recording=new Recording()){
            recording.enable("jdk.ExecutionSample").withPeriod(Duration.ofMillis(10));
            recording.enable("jdk.ThreadSleep").withThreshold(Duration.ZERO).withStackTrace();
            recording.enable("jdk.CPULoad").withPeriod(Duration.ofMillis(50));
            recording.enable("jdk.GarbageCollection");recording.enable("jdk.GCHeapSummary");
            for(Class<? extends Event> type:java.util.List.of(Database.class,Cache.class,Packet.class,Region.class))recording.enable(type).withThreshold(Duration.ZERO).withStackTrace();
            recording.start();busy();
            for(int i=0;i<8;i++){
                Database db=new Database();db.begin();Thread.sleep(2);db.end();db.commit();
                new Cache().commit();new Packet().commit();
                Region region=new Region();region.begin();Thread.sleep(1);region.end();region.commit();
            }
            System.gc();Thread.sleep(150);recording.stop();recording.dump(Path.of(args[0]));
        }
        System.out.println("EnsWright real JFR fixture completed");
    }
}
