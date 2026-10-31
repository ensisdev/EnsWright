package demo;
/** The child can see platform classes but cannot see system/agent classes. */
public class IsolatedMain {
 public static void main(String[] args)throws Exception {
  try(var loader=new java.net.URLClassLoader(new java.net.URL[]{java.nio.file.Path.of(args[0]).toUri().toURL()},ClassLoader.getPlatformClassLoader())){
   loader.loadClass("demo.HooksFixture").getMethod("main",String[].class).invoke(null,(Object)new String[0]);
  }
 }
}
