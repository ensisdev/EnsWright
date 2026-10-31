import java.lang.reflect.*;
import java.nio.file.*;
import java.util.*;
class GenerateStatement {
    public static void main(String[] args)throws Exception {
        StringBuilder s=new StringBuilder("package demo; public class StatementImpl implements java.sql.Statement {\n");
        Set<String> seen=new HashSet<>();
        for(Method m:java.sql.Statement.class.getMethods()){
            if(Modifier.isStatic(m.getModifiers()))continue;
            String signature=m.getName()+Arrays.toString(m.getParameterTypes());if(!seen.add(signature))continue;
            s.append("public ").append(m.getReturnType().getCanonicalName()).append(" ").append(m.getName()).append("(");
            Class<?>[] types=m.getParameterTypes();for(int i=0;i<types.length;i++){if(i>0)s.append(",");s.append(types[i].getCanonicalName()).append(" p").append(i);}s.append(") throws java.sql.SQLException {");
            if(m.getName().equals("execute") && types.length==1 && types[0]==String.class)s.append("if (p0.equals(\"fail-secret-sql\")) throw new java.sql.SQLException(\"expected\");");
            Class<?> result=m.getReturnType();
            if(result==void.class)s.append("return;");else if(result==boolean.class)s.append("return false;");else if(result.isPrimitive())s.append("return 7;");else s.append("return null;");s.append("}\n");
        }
        s.append("}\n");Path file=Path.of(args[0]);Files.createDirectories(file.getParent());Files.writeString(file,s);
    }
}
