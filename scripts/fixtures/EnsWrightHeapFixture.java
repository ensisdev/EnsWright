import java.lang.management.ManagementFactory;
import com.sun.management.HotSpotDiagnosticMXBean;

class EnsWrightHeapFixture {
    static final class Player { final String name = "EnsWrightFixturePlayer"; }
    static final class Holder { final Player player = new Player(); }
    static final Holder ROOT = new Holder();
    public static void main(String[] args) throws Exception {
        ManagementFactory.getPlatformMXBean(HotSpotDiagnosticMXBean.class).dumpHeap(args[0], true);
        System.out.println("EnsWright heap fixture: " + ROOT.player.name);
    }
}
