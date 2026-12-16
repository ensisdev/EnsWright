package demo;
/** Reflection keeps optional test dependencies out of the release agent. */
public class LibraryFixture {
 public static void main(String[] args)throws Exception {
  Class.forName("org.h2.Driver");
  try(var connection=java.sql.DriverManager.getConnection("jdbc:h2:mem:enswright");var statement=connection.createStatement()){
   statement.execute("CREATE TABLE demo(id INT)");statement.executeUpdate("INSERT INTO demo VALUES (7)");
   try(var rs=statement.executeQuery("SELECT id FROM demo")){if(!rs.next()||rs.getInt(1)!=7)throw new AssertionError();}
   try{statement.execute("invalid-secret-sql");throw new AssertionError();}catch(java.sql.SQLException expected){}
  }
  Class<?> builderType=Class.forName("com.github.benmanes.caffeine.cache.Caffeine");Object builder=builderType.getMethod("newBuilder").invoke(null);Object cache=builderType.getMethod("build").invoke(builder);
  Class<?> type=Class.forName("com.github.benmanes.caffeine.cache.Cache");type.getMethod("put",Object.class,Object.class).invoke(cache,"hit","secret-cache-value");
  for(int i=0;i<3;i++)if(type.getMethod("getIfPresent",Object.class).invoke(cache,"hit")==null)throw new AssertionError();
  if(type.getMethod("getIfPresent",Object.class).invoke(cache,"miss")!=null)throw new AssertionError();
  System.out.println("real-libraries-behavior-preserved");
 }
}
